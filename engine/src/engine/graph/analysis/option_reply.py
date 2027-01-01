"""Which options of a question lead straight to a reply (buttons as messages).

An option leads to a reply when its own exit reaches a `RESPOND` or `INFORM` node through
`SET` nodes only (nothing is fetched, written or asked before the words are shown), and the
graph then asks nothing more of its own on that path. Such an option is where a graph says
something in place of doing it (a placeholder hand-off), so the engine also reads its label as
a message. Not such an option:

- an option with no exit of its own (the question's shared `next`): the press is an answer the
  graph goes on to use, such as a picked item;
- the declining exit of a confirmation: declining an offer is an answer, never a request;
- a reply that may be followed by another question of the same graph: the graph carries on
  the talk.

Within one graph only.
"""

from engine.graph.compiled import CompiledEdge, CompiledGraph
from engine.graph.spec.nodes.branch import BranchSpec
from engine.graph.spec.nodes.confirm import ConfirmSpec
from engine.graph.spec.nodes.inform import InformSpec
from engine.graph.spec.nodes.respond import RespondSpec
from engine.graph.spec.nodes.set import SetSpec

_NEXT = "next"
_ACCEPT = "yes"


def option_leads_to_reply(graph: CompiledGraph, node_id: str, option_id: str) -> bool:
    node = graph.nodes.get(node_id)
    if node is None or not node.spec.ASKS_QUESTION:
        return False
    if isinstance(node.spec, ConfirmSpec) and option_id != _ACCEPT:
        return False
    edge = next(
        (
            node.edges[label]
            for label in (f"choice.{option_id}", f"option.{option_id}", option_id)
            if label in node.edges
        ),
        None,
    )
    if edge is None or len(edge.targets) != 1:
        return False
    seen: set[str] = set()
    target = edge.targets[0]
    while target in graph.nodes and target not in seen:
        seen.add(target)
        current = graph.nodes[target]
        if isinstance(current.spec, RespondSpec | InformSpec):
            return not _asks_next(graph, current.edges.get(_NEXT), seen)
        following = current.edges.get(_NEXT)
        if not isinstance(current.spec, SetSpec) or following is None:
            return False
        if len(following.targets) != 1:
            return False
        target = following.targets[0]
    return False


def _asks_next(graph: CompiledGraph, edge: CompiledEdge | None, seen: set[str]) -> bool:
    """Whether any path after a reply reaches another question of this graph through `SET`,
    `RESPOND`, `INFORM` or `BRANCH` nodes (every exit followed)."""
    todo = list(edge.targets) if edge is not None else []
    while todo:
        target = todo.pop()
        current = graph.nodes.get(target)
        if current is None or target in seen:
            continue
        seen.add(target)
        if current.spec.ASKS_QUESTION:
            return True
        if isinstance(current.spec, SetSpec | RespondSpec | InformSpec | BranchSpec):
            todo += [t for e in current.edges.values() for t in e.targets]
    return False
