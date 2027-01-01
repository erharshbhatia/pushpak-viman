"""One scenario's simulated world: engine, the tenant's mock backend, one clock, one contact.

Built fresh for every scenario run by a `WorldFactory` (empty database, fresh mock state,
the same start time), closed at the end. Implements the probe's `ScenarioView`.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from engine.bootstrap import ConversationEngine
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ConversationId, TurnDirection
from engine.domain.outcome import NeedInput
from engine.domain.traversal import TraversalId
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.runtime.durable.sweepers import Sweepers
from simulator.harness.buttons import ShownChoice, shown_choices
from simulator.harness.expected_reading import ScenarioReader
from simulator.harness.faults import VisitFaults
from simulator.harness.focus import current_traversal
from simulator.harness.models import ModelUse
from simulator.harness.settle import ExtraDuty, settle
from simulator.harness.start_inputs import ScenarioStartInputs
from simulator.harness.tracker import TraversalTracker
from simulator.provider import MockWorld
from simulator.spec import ContactSpec


@dataclass(frozen=True, slots=True)
class Contact:
    """Who writes: a channel and the channel's user key (a phone number)."""

    channel: str
    user_key: str


class ChatPort(Protocol):
    """The conversation layer's in-process entry (`StartConversation` + `HandleTurn`)."""

    async def open(self, contact: Contact, *, new: bool) -> ConversationId:
        """Open (or return) the contact's conversation; `new` closes the open one first."""
        ...

    async def send(
        self, contact: Contact, *, text: str | None = None, button: str | None = None
    ) -> ConversationId:
        """Handle one inbound message from `contact`; returns its conversation."""
        ...


class WorldFactory(Protocol):
    async def build(self, scenario_id: str) -> "World": ...


@dataclass(kw_only=True)
class World:
    clock: FrozenClock
    uow_factory: UnitOfWorkFactory
    sweepers: Sweepers
    tracker: TraversalTracker
    mock: MockWorld
    contact: Contact
    chat: ChatPort
    graph_under_test: str
    model_use: ModelUse
    visit_faults: VisitFaults = field(default_factory=VisitFaults)
    extra_duties: Sequence[ExtraDuty] = ()
    engine: ConversationEngine | None = None
    """The world's conversation engine (a preview world reaches its router and use cases)."""
    reader: ScenarioReader | None = None
    """Takes a scenario's expected model decision for the next turn (`user: {text, model}`)."""
    start_inputs: ScenarioStartInputs | None = None
    """Hands a scenario's `start_inputs:` to the first start of the graph under test."""
    closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)
    _conversations: list[ConversationId] = field(default_factory=list)
    _current: ConversationId | None = None

    # --- ScenarioView ----------------------------------------------------------------------

    @property
    def conversations(self) -> Sequence[ConversationId]:
        return tuple(self._conversations)

    @property
    def current_conversation(self) -> ConversationId | None:
        return self._current

    # --- actions ---------------------------------------------------------------------------

    async def use_contact(self, spec: ContactSpec) -> None:
        """Write from `spec`'s channel and mobile (the scenario's mobile when omitted);
        `new: true` ends the open conversation and opens a fresh one (continuity, X4)."""
        self.contact = Contact(spec.channel.lower(), spec.mobile or self.contact.user_key)
        self._enter(await self.chat.open(self.contact, new=spec.new))

    async def send(self, *, text: str | None = None, button: str | None = None) -> None:
        self._enter(await self.chat.send(self.contact, text=text, button=button))

    async def settle(self) -> None:
        await settle(self.sweepers, self.uow_factory, extra=self.extra_duties)

    def _enter(self, conversation: ConversationId) -> None:
        self._current = conversation
        if conversation not in self._conversations:
            self._conversations.append(conversation)

    async def shown_choices(self) -> list[ShownChoice]:
        """The choices of the latest reply in the current conversation."""
        if self._current is None:
            return []
        async with self.uow_factory() as uow:
            turns = await uow.turns.recent(self._current, limit=20)
        for turn in turns:  # newest first
            if turn.direction is TurnDirection.OUT:
                return shown_choices(turn.content)
        return []

    async def pending(self) -> tuple[TraversalId, NeedInput] | None:
        """The current traversal's pending question."""
        async with self.uow_factory() as uow:
            traversal = await current_traversal(uow, self._current, self.tracker.touched)
        if traversal is None or traversal.prompt is None:
            return None
        return traversal.id, traversal.prompt.question

    async def aclose(self) -> None:
        for close in reversed(self.closers):
            await close()
        self.closers.clear()
