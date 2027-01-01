"""Whether a run has done nothing the customer or the outside world could notice: read from its
visit log, no new storage.

A run is quiet while it has only walked and is waiting at its first question: no visit said
anything (no message), no visit wrote or handed off, no wait was opened, no question was asked
before the pending one, no question used a value carried or placed for it, and nothing
failed. A background run that is quiet when it comes to the
front was started before the conversation knew what it knows now (the account the customer
confirmed, values they gave); ending it and starting it again lets its start fill use them, and
nobody can tell it ran.
"""

from collections.abc import Sequence

from engine.domain.conversation import ConfirmedCustomer, ConversationId
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.domain.visit import NodeVisit, VisitStatus
from engine.persistence.ports.uow import UnitOfWorkFactory

MAX_QUIET_VISITS = 200
"""Visits read to judge a run; a run with more is not quiet."""
NOISY_NODE_TYPES = frozenset({"ACT", "HANDOFF"})
"""Node types whose visit acts outside the run (a write, a handoff), whatever it returned."""


def quiet(visits: Sequence[NodeVisit]) -> bool:
    """`visits` (one run's, any order) show a run quiet at its first question (docstring)."""
    ordered = sorted(visits, key=lambda v: v.visit_seq)
    if not ordered or ordered[-1].status is not VisitStatus.YIELDED:
        return False
    for visit in ordered[:-1]:
        if visit.status is not VisitStatus.COMPLETED or visit.node_type in NOISY_NODE_TYPES:
            return False
        if visit.result.get("messages") or "question" in visit.result:
            return False
        audit = visit.result.get("audit")
        if isinstance(audit, dict) and "prefilled" in audit:
            # It already used a value carried or placed for it; a new run might not get it
            # again (a placed answer is used once), so it is not started again.
            return False
    return True


async def is_quiet(uow_factory: UnitOfWorkFactory, tid: TraversalId, turn: TurnId) -> bool:
    """The run's visit log read in one unit of work (reads only). A run `turn` itself started
    or moved (a replayed turn finds the run its first attempt started) is not judged quiet, so
    a replay never ends it again."""
    async with uow_factory() as uow:
        if await uow.turn_results.get(tid, turn) is not None:
            return False
        page = await uow.node_visits.list_for_traversal(tid, limit=MAX_QUIET_VISITS + 1)
    visits = page.items
    return len(visits) <= MAX_QUIET_VISITS and quiet(visits)


async def stored_confirmation(
    uow_factory: UnitOfWorkFactory, conversation_id: ConversationId
) -> ConfirmedCustomer | None:
    """The account confirmation as stored now: a workflow may have confirmed one earlier in
    this same turn (`engine.contact.link_customer` merges it into the stored state, which the
    turn's own state does not see until its save)."""
    async with uow_factory() as uow:
        record = await uow.conversation_states.load(conversation_id)
    return record.state.confirmed_customer if record is not None else None
