"""What the background run said out of sight, and whether it should start again: read from its visit
log and the outbox, no new storage.

A timer wake of the background objective's run while the front objective's run is live says
nothing (`ConversationOutcomeListener`): a timeout or expiry line must never appear mid front
flow. What that wake's visits said stays in the visit log, unsent (no outbox row carries its
delivery key). Whoever next holds the conversation finds it here:

- the turn, under the conversation lease (`ConversationSession.load`), keeps those messages as
  held lines (`ConversationState.held`, `kind=None`: said word for word, never re-worded), so they
  go out once, when the front request ends;
- the listener, when the front request ends on a wake (`listener._next_up`), sends them.

One exception (truthfulness): a held question the customer never saw expired, and the run had
said, written and asked nothing before it (`quiet_run.quiet`). An expiry line ("closed because
there was no reply") would be untrue: nothing was asked. Nothing is said; the request was
never served, so it is started again when it comes to the front (`restart`), as a background
run that is still quiet is. A run whose expiry walk wrote, handed off,
waited or asked again is never started again (a second run would repeat its writes).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from engine.conversation.lines import LineKind
from engine.conversation.quiet_run import NOISY_NODE_TYPES, quiet
from engine.domain.case import CaseId
from engine.domain.conversation import (
    MAX_HELD_LINES,
    MAX_QUEUED_OBJECTIVES,
    HeldLine,
    ObjectiveAgenda,
)
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.visit import NodeVisit, VisitStatus
from engine.persistence.ports.uow import UnitOfWork

MAX_LANE_RUNS = 5
"""Runs of the background objective read (one live at most; a restart adds one)."""
MAX_LANE_VISITS = 200
"""Visits of its newest run read; a longer run is judged by its first page only."""
EXPIRED_REASON = "PROMPT_EXPIRED"


@dataclass(frozen=True, slots=True, kw_only=True)
class RunMessage:
    """A message a visit produced, with the delivery key its checkpoint gave it."""

    delivery_key: str
    text: str
    response_id: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class LaneEnd:
    lines: tuple[HeldLine, ...] = ()
    """Messages of the run never sent, oldest first (at most `MAX_HELD_LINES`)."""
    restart: bool = False
    """The run ended at the expiry of a question the customer never saw, having done nothing
    else: start the request again when it comes to the front."""


def run_messages(traversal_id: TraversalId, visits: Sequence[NodeVisit]) -> list[RunMessage]:
    """Messages of the run's visits other than its questions, in order, keyed as the runtime
    keyed them (`traversal:visit_seq:index`). A question (a `YIELDED` visit) is never one: a
    background run's question is asked again when it comes to the front."""
    found: list[RunMessage] = []
    for visit in sorted(visits, key=lambda v: v.visit_seq):
        if visit.status is VisitStatus.YIELDED:
            continue
        raw = visit.result.get("messages")
        if not isinstance(raw, list):
            continue
        for index, message in enumerate(raw):
            if not isinstance(message, dict):
                continue
            text = message.get("text")
            if not isinstance(text, str) or not text.strip():
                continue
            response = message.get("response_id")
            found.append(
                RunMessage(
                    delivery_key=f"{traversal_id}:{visit.visit_seq}:{index}",
                    text=text,
                    response_id=response if isinstance(response, str) else None,
                )
            )
    return found


def expired_unseen(visits: Sequence[NodeVisit]) -> bool:
    """The run walked quietly to its first question (`quiet_run.quiet`), that question
    expired, and the walk after it only said things (no write, handoff, wait or question)."""
    ordered = sorted(visits, key=lambda v: v.visit_seq)
    first = next((i for i, v in enumerate(ordered) if v.status is VisitStatus.YIELDED), None)
    if first is None or first + 1 >= len(ordered) or not quiet(ordered[: first + 1]):
        return False
    question, after = ordered[first], ordered[first + 1 :]
    if not _expiry(after[0], question.node_id):
        return False
    return all(
        v.node_type not in NOISY_NODE_TYPES
        and v.status not in (VisitStatus.YIELDED, VisitStatus.WAITING)
        for v in after
    )


def _expiry(visit: NodeVisit, node_id: str) -> bool:
    """The visit that left the question because it expired: its `timeout` edge, the root
    graph's `on_prompt_expired` (`expired`), or a failure for want of one."""
    if visit.node_id != node_id:
        return False
    return (
        visit.edge_label == "timeout"
        or visit.result.get("expired") is True
        or visit.result.get("reason") == EXPIRED_REASON
    )


async def lane_end(
    uow: UnitOfWork,
    lane: CaseId,
    *,
    intent: str | None,
    tenant_id: str,
    failed: str,
    held: Sequence[HeldLine] = (),
) -> LaneEnd:
    """What the background objective `lane`'s newest run said and nobody sent (messages whose
    delivery key no outbox row carries, and not held already in `held`), and the `failed`
    line (the conversation's own, `LineKind.FAILED`) when it failed having said nothing; or,
    when it ended at the expiry of a question nobody saw, nothing said and `restart`. Reads
    only."""
    runs = await uow.traversals.list_for_cases([lane], limit=MAX_LANE_RUNS)
    run = _newest(runs)
    if run is None:
        return LaneEnd()
    page = await uow.node_visits.list_for_traversal(run.id, limit=MAX_LANE_VISITS)
    visits = page.items
    if run.status.is_terminal and expired_unseen(visits):
        return LaneEnd(restart=True)
    kept = {line.delivery_key for line in held}
    said = run_messages(run.id, visits)
    lines: list[HeldLine] = []
    if run.status is TraversalStatus.FAILED and not said:
        line = HeldLine(
            objective=lane,
            intent=intent,
            kind=LineKind.FAILED.value,
            text=failed,
            delivery_key=f"{run.id}:failed",
        )
        said_before = await uow.outbox.get_by_dedupe_key(tenant_id, line.delivery_key)
        if line.delivery_key not in kept and said_before is None:
            lines.append(line)
    for message in said:
        if message.delivery_key in kept:
            continue
        if await uow.outbox.get_by_dedupe_key(tenant_id, message.delivery_key) is not None:
            continue
        lines.append(
            HeldLine(
                objective=lane,
                intent=intent,
                kind=None,
                text=message.text,
                delivery_key=message.delivery_key,
                response_id=message.response_id,
            )
        )
    return LaneEnd(lines=tuple(lines[-MAX_HELD_LINES:]))


def _newest(runs: Sequence[Traversal]) -> Traversal | None:
    live = [r for r in runs if not r.status.is_terminal]
    if live:
        return live[0]
    return max(runs, key=lambda r: r.created_at, default=None)


def to_queue_front(objectives: ObjectiveAgenda, lane: UUID) -> ObjectiveAgenda:
    """The background objective `lane`, to be started again, leaves its lane for the front of
    the queue (the customer asked for it before anything queued): when the front request ends
    out of sight it is asked about as next up, since no run can be started then."""
    if objectives.background != lane:
        return objectives
    queued = (lane, *(o for o in objectives.queued if o != lane))[:MAX_QUEUED_OBJECTIVES]
    return objectives.model_copy(update={"background": None, "queued": queued})


def with_lines(held: Sequence[HeldLine], lines: Sequence[HeldLine]) -> tuple[HeldLine, ...]:
    """`held` with `lines` added after it (none twice, by delivery key), the newest
    `MAX_HELD_LINES` kept."""
    known = {line.delivery_key for line in held}
    added = tuple(line for line in lines if line.delivery_key not in known)
    return (*held, *added)[-MAX_HELD_LINES:]
