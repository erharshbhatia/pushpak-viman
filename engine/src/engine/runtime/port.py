"""`GraphRuntime`: the durable graph runtime port.

The deterministic dispatch policy is its only caller for turns; event intake calls `signal`. Any
implementation (the Postgres-backed `DurableGraphRuntime` today; a Temporal or Restate adapter
later) must pass the runtime conformance suite (`tests/runtime/conformance/`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.case import CaseId
from engine.domain.conversation import ContactInfo, ConversationId
from engine.domain.errors import EngineError
from engine.domain.facts import Fact
from engine.domain.outcome import NeedInput, RenderedMessage, TraversalOutcome
from engine.domain.placement import PlacedAnswer
from engine.domain.signal import Signal
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.domain.wait import WaitKind
from engine.expr.unknown import Unknown, Value
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.jumps import VisitedMenu
from engine.runtime.services import WakeTrigger

__all__ = ["WakeTrigger"]


class TraversalNotFound(EngineError):
    """No traversal has this id."""


class TraversalBusy(EngineError):
    """Another worker holds the traversal's lease; retry shortly."""


class GraphsNotLoaded(TraversalBusy):
    """A graph version the traversal is on is not loaded in this process, even after one
    refresh from the database (a process that has not reloaded yet). Nothing was
    visited and the traversal is unchanged; retry shortly (it is a `TraversalBusy`)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class StartRequest:
    graph: str
    """Graph `id@version` (pinned: the traversal keeps it): a root graph, or a
    subgraph started directly (then `inputs` are its interface inputs)."""
    case_id: CaseId
    inputs: Mapping[str, Fact] = field(default_factory=dict)
    """Initial `ctx` facts (declared slots) for a root graph; interface inputs for a subgraph."""
    turn: Turn | None = None
    """The turn that started it; readable as `turn`; its outcome is saved like `deliver_turn`."""
    origin_conversation_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class Started:
    traversal_id: TraversalId
    outcome: TraversalOutcome


@dataclass(frozen=True, slots=True)
class AlreadyOpen:
    """The case already has an open traversal of this root graph: resume it."""

    traversal_id: TraversalId
    status: TraversalStatus


type StartResult = Started | AlreadyOpen


@dataclass(frozen=True, slots=True)
class SignalAccepted:
    signal_id: UUID
    duplicate: bool
    """True when the dedupe key was already in the mailbox (nothing new stored)."""


@dataclass(frozen=True, slots=True)
class Cancelled:
    traversal_id: TraversalId


@dataclass(frozen=True, slots=True)
class AlreadyEnded:
    traversal_id: TraversalId
    status: TraversalStatus


type CancelResult = Cancelled | AlreadyEnded


@dataclass(frozen=True, slots=True)
class HumanRequestNotAllowed:
    """The traversal's root graph declares no `defaults.on_human_request`:
    nothing moved and the turn was not consumed."""

    traversal_id: TraversalId


PREVIOUS_QUESTION = "<previous>"
"""The `menu` of `GraphRuntime.jump` that moves the run back to the question
it asked before the pending one (`runtime.jumps.previous_question`), whatever its kind."""
PENDING_QUESTION = "<pending>"
"""The `menu` of `GraphRuntime.jump` that asks the pending
question afresh (`runtime.jumps.pending_question`): the node is visited again as on its first
visit, so a value given earlier and placed for it is offered keep-or-change."""


@dataclass(frozen=True, slots=True)
class JumpRefused:
    """The run is not asking a question, or the menu is not one it asked in a
    frame (or below a call) still on the stack: nothing moved and the turn was not consumed."""

    traversal_id: TraversalId


@dataclass(frozen=True, slots=True, kw_only=True)
class FrameView:
    graph: str
    cursor: str


@dataclass(frozen=True, slots=True, kw_only=True)
class WaitView:
    node_id: str
    kind: WaitKind
    event_source: str | None
    deadline_at: datetime | None


@dataclass(frozen=True, slots=True, kw_only=True)
class TraversalView:
    """A read-only summary for the conversation layer, CLI, and tests."""

    traversal_id: TraversalId
    case_id: CaseId
    graph: str
    status: TraversalStatus
    frames: tuple[FrameView, ...]
    version: int
    created_at: datetime
    updated_at: datetime
    pending_question: NeedInput | None = None
    wait: WaitView | None = None
    outcome: str | None = None
    completed_at: datetime | None = None

    @property
    def cursor(self) -> str:
        return self.frames[-1].cursor


class GraphRuntime(Protocol):
    async def start_traversal(self, request: StartRequest) -> StartResult:
        """Create a traversal of a root graph for a case and walk it to its first pause.

        Returns `AlreadyOpen` (and starts nothing) when the case has an open traversal of the
        same root graph."""
        ...

    async def deliver_turn(self, traversal_id: TraversalId, turn: Turn) -> TraversalOutcome:
        """Offer a customer turn to the traversal and walk to the next pause.

        Idempotent on `turn.id`: a repeated turn returns the saved outcome and never advances
        the traversal twice. A pending question takes the turn as its answer; a wait node
        follows its `turn` edge, or returns `Waiting` with the wait left untouched. Raises
        `TraversalNotFound`, or `TraversalBusy` if another worker holds the lease past the busy
        wait."""
        ...

    async def signal(self, traversal_id: TraversalId, signal: Signal) -> SignalAccepted:
        """Store a signal in the traversal's mailbox (idempotent on `dedupe_key`), announce
        it, and advance the traversal if its wait accepts it. A signal that arrives before
        its wait opens stays buffered."""
        ...

    async def cancel(self, traversal_id: TraversalId, reason: str) -> CancelResult:
        """End a traversal as `CANCELLED`, closing its wait and timers."""
        ...

    async def request_human(
        self, traversal_id: TraversalId, turn: Turn
    ) -> TraversalOutcome | HumanRequestNotAllowed:
        """The customer asked for a person. When the root graph declares
        `defaults.on_human_request`, every frame above the root is popped, the pending
        question (and its expiry timer) or the open wait is closed, and the walk continues at
        that node to the next pause; otherwise `HumanRequestNotAllowed` and nothing moves.

        Idempotent on `turn.id` like `deliver_turn`. Raises `TraversalNotFound`, or
        `TraversalBusy` if another worker holds the lease past the busy wait."""
        ...

    async def menus(self, traversal_id: TraversalId) -> tuple[VisitedMenu, ...]:
        """The menus the run asked before its pending question, as asked, with
        where a jump back to each lands (`runtime.jumps`); empty unless it awaits input."""
        ...

    async def jump(
        self, traversal_id: TraversalId, turn: Turn, menu: str
    ) -> TraversalOutcome | JumpRefused:
        """Move a run awaiting input back to the menu `menu` (`<graph>/<node>`)
        it asked in this run, closing the pending question, and walk to the next pause. The
        menu (or the subgraph call above it) is visited afresh. `PREVIOUS_QUESTION` moves it
        back to the question asked before the pending one, never past a completed write;
        `PENDING_QUESTION` visits the pending question itself afresh. Idempotent on `turn.id`
        like `deliver_turn`."""
        ...

    async def get(self, traversal_id: TraversalId) -> TraversalView | None: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class OutcomeEvent:
    traversal_id: TraversalId
    case_id: CaseId
    trigger: WakeTrigger
    outcome: TraversalOutcome
    turn_id: TurnId | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class MessagesEvent:
    """The customer-facing messages one committed visit produced; each carries its
    `delivery_key`."""

    traversal_id: TraversalId
    case_id: CaseId
    trigger: WakeTrigger
    messages: tuple[RenderedMessage, ...]
    turn_id: TurnId | None = None


class MessagePhraser(Protocol):
    """Model-phrases one `LLM_PHRASED` message of a turn or start wake.

    Called by the wake loop between visits, outside every database transaction, with the
    message as the visit rendered it; returns the text to send. The loop sends the message's
    fallback text instead if this raises or runs past `WakeSettings.phrasing_timeout`.
    `turn_id` is the turn being answered (None when no turn started the wake)."""

    async def phrase(
        self, traversal_id: TraversalId, message: RenderedMessage, turn_id: TurnId | None
    ) -> str: ...


class OutcomeListener(Protocol):
    """Receives what a wake produced for the customer, inside the unit of work that commits it.

    `on_messages` is called by every checkpoint that produced messages, in that checkpoint's
    unit of work, so a message is enqueued iff its visit committed. `on_outcome`
    is called once, in the final checkpoint's unit of work, for every wake that changed a
    traversal (the conversation layer adds what the outcome itself asks for, such as the pending
    question)."""

    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None: ...

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None: ...


@dataclass(frozen=True, slots=True)
class ConversationView:
    values: Value | Unknown
    contact: ContactInfo | None = field(default=None, repr=False)
    caller_address: str | None = field(default=None, repr=False)
    """The verified channel address of the wake's own conversation, whether or not it is the
    traversal's opening one: whoever is served now, not whoever began."""
    turn_session_id: str | None = None
    """The channel platform's session of the turn, for connectors."""
    placed: Mapping[str, PlacedAnswer] = field(default_factory=dict, repr=False)
    """Answers placed on the traversal's objective; empty when none."""
    last_turn_id: UUID | None = field(default=None, compare=False)
    """The turn the conversation handled last (for a background wake: the newest customer
    turn before it). Tracing links a wake to that turn's trace; nothing else reads it."""


@dataclass(frozen=True, slots=True)
class OpeningChat:
    """The traversal's opening conversation, its channel and the channel platform's session of
    its last inbound turn; each is None when there is none."""

    conversation_id: ConversationId | None = None
    channel: str | None = None
    turn_session_id: str | None = None


class ConversationContext(Protocol):
    """Supplies the `conversation` variable (channel, language, contact) for a wake (graph-format
    §5.1): the conversation of the turn being delivered, else the conversation the traversal's case
    was last worked on in. Reads only, inside the wake's unit of work."""

    async def load(
        self, uow: UnitOfWork, traversal: Traversal, turn: Turn | None
    ) -> ConversationView: ...

    async def opening_chat(
        self, uow: UnitOfWork, traversal: Traversal, turn_id: TurnId | None
    ) -> OpeningChat:
        """The traversal's opening conversation, for telling a connector how the traversal
        ended: one source for every ending, whichever wake (or cancel) ended it.
        `turn_id` is the delivered turn of a turn wake, None otherwise."""
        ...


class NoOutcomeListener:
    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None:
        return None

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None:
        return None
