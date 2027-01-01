"""The scenario's traversals and which one is "current" (graph-format §12).

Current = the live run of the current conversation's active objective; with
no active objective, the traversal the scenario touched last (so `status: COMPLETED` is
visible).
"""

from collections.abc import Sequence

from engine.domain.case import CaseId
from engine.domain.conversation import ConversationId
from engine.domain.traversal import Traversal, TraversalId
from engine.persistence.ports.uow import UnitOfWork


async def current_traversal(
    uow: UnitOfWork, conversation: ConversationId | None, touched: Sequence[TraversalId]
) -> Traversal | None:
    focused = await focused_traversal(uow, conversation)
    if focused is not None:
        return focused
    return await uow.traversals.get(touched[-1]) if touched else None


async def focused_traversal(
    uow: UnitOfWork, conversation: ConversationId | None
) -> Traversal | None:
    if conversation is None:
        return None
    record = await uow.conversation_states.load(conversation)
    active = record.state.objectives.active if record is not None else None
    if active is None:
        return None
    runs = await uow.traversals.list_open_for_cases([CaseId(active)], limit=1)
    return runs[0] if runs else None


async def latest_of_root(
    uow: UnitOfWork, graph_id: str, touched: Sequence[TraversalId]
) -> Traversal | None:
    """The most recently created traversal of root graph `graph_id`."""
    for traversal_id in sorted(touched, reverse=True):
        traversal = await uow.traversals.get(traversal_id)
        if traversal is not None and traversal.graph_id == graph_id:
            return traversal
    return None
