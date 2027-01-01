"""A traversal: one run of a root graph for a case, with its frame stack.

The `traversal` row stores the scalar columns; the frame stack and the pause state below
(`wait`, `prompt`, `active_turn`, `last_input_turn_id`, `last_visit_seq`) are stored whole in
`frame_stack` (JSONB) and replaced at every checkpoint. The walker builds a new instance per
visit (`dataclasses.replace`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import NewType
from uuid import UUID

from engine.domain.case import CaseId
from engine.domain.facts import Fact
from engine.domain.outcome import NeedInput
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.domain.wait import WaitKind

TraversalId = NewType("TraversalId", UUID)


class TraversalStatus(StrEnum):
    RUNNING = "RUNNING"
    AWAITING_INPUT = "AWAITING_INPUT"
    WAITING_EVENT = "WAITING_EVENT"
    WAITING_TIMER = "WAITING_TIMER"
    WAITING_HUMAN = "WAITING_HUMAN"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @property
    def is_terminal(self) -> bool:
        return self in TERMINAL_STATUSES

    @property
    def is_waiting(self) -> bool:
        return self in WAITING_STATUSES


TERMINAL_STATUSES = frozenset(
    {TraversalStatus.COMPLETED, TraversalStatus.FAILED, TraversalStatus.CANCELLED}
)
WAITING_STATUSES = frozenset(
    {TraversalStatus.WAITING_EVENT, TraversalStatus.WAITING_TIMER, TraversalStatus.WAITING_HUMAN}
)


@dataclass(frozen=True, slots=True)
class SubgraphReturn:
    """A finished subgraph's outcome and outputs, waiting for its `SUBGRAPH` node to map them."""

    outcome: str
    output: Mapping[str, Fact] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class Frame:
    """One level of the frame stack: a graph version, its cursor, and its `ctx`."""

    graph_id: str
    graph_version: int
    cursor: str
    ctx: Mapping[str, Fact] = field(default_factory=dict)
    inputs: Mapping[str, Fact] = field(default_factory=dict)
    attempts: Mapping[str, int] = field(default_factory=dict)
    """`COLLECT` attempts per node id in this frame (ID-6)."""
    returned: SubgraphReturn | None = None
    """Set on the caller's frame when its subgraph completed; consumed by the `SUBGRAPH` node."""


@dataclass(frozen=True, slots=True, kw_only=True)
class OpenWait:
    """The open wait (mirrors `traversal_wait`); it survives `turn` and hint detours."""

    node_id: str
    frame_depth: int
    kind: WaitKind
    opened_visit_seq: int
    event_source: str | None = None
    event_key: str | None = None
    """The evaluated `WAIT_EVENT.key`; with it, only events for this key match."""
    hint_sources: tuple[str, ...] = ()
    deadline_at: datetime | None = None
    timer_id: UUID | None = None
    """The wait's timer (`WAIT`, `TIMEOUT`, or `SLA`); only its `TIMER_FIRED` signal matches."""
    human_task_id: UUID | None = None
    """`HUMAN` waits: the task whose release (`AGENT_RELEASE` for this id) ends the wait."""
    reason_codes: tuple[str, ...] = ()
    """`HUMAN` waits: why the case was handed off (reported in the `Handoff` outcome)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PendingPrompt:
    """The question a dialogue node asked and is waiting on (it can expire)."""

    node_id: str
    frame_depth: int
    question: NeedInput
    timer_id: UUID | None = None
    """The `PROMPT_EXPIRY` timer; only its `TIMER_FIRED` signal expires this question."""
    state: Mapping[str, JsonValue] = field(default_factory=dict)
    """What the node needs to interpret the answer (e.g. the options it offered, as encoded
    values), so an answer never depends on facts that went stale while waiting."""
    asked_at: datetime | None = None
    """When the question was asked (walker clock); None on prompts stored
    before it was recorded."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Traversal:
    id: TraversalId
    tenant_id: str
    case_id: CaseId
    graph_id: str
    graph_version: int
    status: TraversalStatus
    frames: tuple[Frame, ...]
    version: int
    created_at: datetime
    updated_at: datetime
    origin_conversation_id: UUID | None = None
    outcome: str | None = None
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    completed_at: datetime | None = None
    wait: OpenWait | None = None
    prompt: PendingPrompt | None = None
    active_turn: Turn | None = None
    """The turn this traversal is consuming; kept until its `turn_result` is saved, so a
    crash mid-wake never offers the same turn to a second question."""
    last_input_turn_id: TurnId | None = None
    """The input that advanced the traversal, retained for timer and signal replies.
    A detour that keeps a wait open leaves the wait's original input in place."""
    last_visit_seq: int = 0
    wake_failures: int = 0
    """Consecutive wakes that raised; any checkpoint resets it."""

    @property
    def top(self) -> Frame:
        return self.frames[-1]

    @property
    def depth(self) -> int:
        """Index of the top frame (0 = the root graph's frame)."""
        return len(self.frames) - 1
