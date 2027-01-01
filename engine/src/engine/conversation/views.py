"""What the conversation layer knows about one open traversal (read from repositories)."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from engine.domain.case import CaseId
from engine.domain.outcome import NeedInput
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.wait import WaitKind

WRITE_IN_FLIGHT_STATUSES = frozenset({TraversalStatus.WAITING_EVENT, TraversalStatus.WAITING_HUMAN})
"""A traversal waiting for an event or a person has usually started something outside
(an order, a ticket, a handoff); cancelling it would abandon that."""


@dataclass(frozen=True, slots=True, kw_only=True)
class HandoffTask:
    """The active human task of a traversal waiting for a person."""

    task_id: UUID
    claimed: bool
    """A team member picked it up (`CLAIMED`)."""
    conversation_id: UUID | None = None
    """The conversation the task was created from."""
    person_requested: bool = False
    """That conversation recorded that the customer asked for a person (read for a run of
    another conversation; this conversation's own record is its state)."""
    voice_transfer: bool = False
    """This task recorded a phone transfer and cannot own a later phone call."""


@dataclass(frozen=True, slots=True, kw_only=True)
class OpenTraversal:
    traversal_id: TraversalId
    graph: str
    """Root graph `id@version`."""
    graph_id: str
    title: str
    status: TraversalStatus
    created_at: datetime
    updated_at: datetime
    pending: NeedInput | None = None
    pending_asked_at: datetime | None = None
    """When the pending question was asked; a prompt stored before this was recorded counts
    as asked at the traversal's `updated_at`, which a waiting traversal does not move."""
    wait_kind: WaitKind | None = None
    wait_node: str | None = None
    wait_reason: str | None = None
    """Customer-safe description of what the wait expects (node description or source)."""
    cursor: str = ""
    cursor_graph: str = ""
    """`id@version` of the graph whose node `cursor` is: the root graph, or the called graph
    the run is inside (the top frame), so a question asked in a called graph is analysed in
    that graph."""
    has_unresolved_write: bool = False
    case_id: CaseId | None = None
    """The objective the traversal runs for."""
    task: HandoffTask | None = None
    """Its active human task, while it waits for a person."""
    voice_handoff_call_id: str | None = None
    serving: Mapping[str, str] = field(default_factory=dict)
    """What the run works on so far, for the reading only (`serving.serving`):
    short customer or enterprise values by slot name, personal ones masked."""

    @property
    def has_write_in_flight(self) -> bool:
        return self.has_unresolved_write or self.status in WRITE_IN_FLIGHT_STATUSES

    @property
    def is_waiting(self) -> bool:
        return self.status.is_waiting


def with_person(view: OpenTraversal, requested: Collection[UUID] = ()) -> bool:
    """A person owns the chat through this run: it waits for a person and
    its task was picked up, or the task exists because the customer asked for a person
    (`requested`: this conversation's `person_requested`). A run waiting for a person whose
    task nobody picked up yet is only "with the team": the bot keeps serving other
    requests. A waiting run with no active task counts as with a person."""
    if view.status is not TraversalStatus.WAITING_HUMAN:
        return False
    task = view.task
    if task is None:
        return True
    return task.claimed or task.person_requested or task.task_id in requested


def with_team(view: OpenTraversal, requested: Collection[UUID] = ()) -> bool:
    """The run waits for a person nobody picked up yet."""
    return view.status is TraversalStatus.WAITING_HUMAN and not with_person(view, requested)


def open_traversal(
    traversal: Traversal,
    *,
    title: str,
    has_unresolved_write: bool = False,
    wait_reason: str | None = None,
    task: HandoffTask | None = None,
    serving: Mapping[str, str] | None = None,
) -> OpenTraversal:
    wait = traversal.wait
    prompt = traversal.prompt
    origin = traversal.frames[0].ctx.get("voice_handoff_call_id")
    return OpenTraversal(
        traversal_id=traversal.id,
        graph=f"{traversal.graph_id}@{traversal.graph_version}",
        graph_id=traversal.graph_id,
        title=title,
        status=traversal.status,
        created_at=traversal.created_at,
        updated_at=traversal.updated_at,
        pending=prompt.question if prompt is not None else None,
        pending_asked_at=(prompt.asked_at or traversal.updated_at) if prompt is not None else None,
        wait_kind=wait.kind if wait is not None else None,
        wait_node=wait.node_id if wait is not None else None,
        wait_reason=wait_reason,
        cursor=traversal.top.cursor,
        cursor_graph=f"{traversal.top.graph_id}@{traversal.top.graph_version}",
        has_unresolved_write=has_unresolved_write,
        case_id=traversal.case_id,
        task=task,
        voice_handoff_call_id=origin.value if origin and isinstance(origin.value, str) else None,
        serving=dict(serving or {}),
    )
