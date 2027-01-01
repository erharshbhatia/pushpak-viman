"""The runs of the conversation's objectives, as the conversation layer sees them for one turn.

The open set is the live runs of the objectives on the agenda: the active
one and the paused ones. A customer's open objectives elsewhere are reached by asking for them
(`Objectives.find_repeat`, confirmed first), never offered on their own.
"""

from collections.abc import Iterable

from engine.conversation.serving import serving
from engine.conversation.views import HandoffTask, OpenTraversal, open_traversal
from engine.domain.contact import ContactChannel
from engine.domain.conversation import ConversationId
from engine.domain.human_task import HumanTaskStatus
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.graph.compiled import CompiledNode
from engine.graph.registry import GraphRegistry
from engine.graph.spec.nodes.handoff import HandoffSpec
from engine.persistence.ports.uow import UnitOfWork
from engine.response.tool_evidence import has_unresolved_write

MAX_TOOL_CALLS = 200


async def load_runs(
    uow: UnitOfWork, runs: Iterable[TraversalId], *, graphs: GraphRegistry
) -> dict[TraversalId, OpenTraversal]:
    """Views of `runs` that are still open."""
    found: dict[TraversalId, OpenTraversal] = {}
    for run in dict.fromkeys(runs):
        view = await load_one(uow, run, graphs=graphs)
        if view is not None:
            found[run] = view
    return found


async def load_one(
    uow: UnitOfWork, traversal_id: TraversalId, *, graphs: GraphRegistry
) -> OpenTraversal | None:
    traversal = await uow.traversals.get(traversal_id)
    if traversal is None or traversal.status.is_terminal:
        return None
    return await _view(uow, traversal, graphs)


async def _view(
    uow: UnitOfWork,
    traversal: Traversal,
    graphs: GraphRegistry,
) -> OpenTraversal:
    page = await uow.tool_calls.list_for_traversal(traversal.id, limit=MAX_TOOL_CALLS)
    return open_traversal(
        traversal,
        title=graph_title(graphs, f"{traversal.graph_id}@{traversal.graph_version}"),
        has_unresolved_write=has_unresolved_write(page.items),
        wait_reason=wait_reason(traversal, graphs),
        task=await _handoff_task(uow, traversal, graphs),
        serving=serving(traversal, graphs),
    )


async def _handoff_task(
    uow: UnitOfWork, traversal: Traversal, graphs: GraphRegistry
) -> HandoffTask | None:
    """The active task of a run waiting for a person: whether someone picked it up decides
    who answers the customer."""
    if traversal.status is not TraversalStatus.WAITING_HUMAN:
        return None
    task = await uow.human_tasks.get_active_for_traversal(traversal.id)
    if task is None:
        return None
    node = _waiting_node(traversal, graphs)
    voice_transfer = False
    if (
        node is not None
        and isinstance(node.spec, HandoffSpec)
        and node.spec.voice_transfer_to is not None
        and task.conversation_id is not None
    ):
        origin = await uow.conversation_states.load(ConversationId(task.conversation_id))
        voice_transfer = (
            origin is not None and origin.state.contact.routing_channel() is ContactChannel.VOICE
        )
    return HandoffTask(
        task_id=task.task_id,
        claimed=task.status is HumanTaskStatus.CLAIMED,
        conversation_id=task.conversation_id,
        voice_transfer=voice_transfer,
    )


def wait_reason(traversal: Traversal, graphs: GraphRegistry) -> str | None:
    """What an open wait expects, in customer-safe words: the wait node's description, else
    its event source, else the wait kind."""
    wait = traversal.wait
    if wait is None:
        return None
    node = _waiting_node(traversal, graphs)
    if node is not None and node.spec.description:
        return node.spec.description
    return wait.event_source or wait.kind.value.lower()


def _waiting_node(traversal: Traversal, graphs: GraphRegistry) -> CompiledNode | None:
    wait = traversal.wait
    if wait is None or wait.frame_depth >= len(traversal.frames):
        return None
    frame = traversal.frames[wait.frame_depth]
    graph = graphs.get(f"{frame.graph_id}@{frame.graph_version}")
    return graph.nodes.get(wait.node_id) if graph is not None else None


def graph_title(graphs: GraphRegistry, ref: str) -> str:
    graph = graphs.get(ref)
    return graph.spec.graph.title if graph is not None else ref
