"""Which confirmations gate a write.

A `CONFIRM` gates a write when its `yes` edge reaches an `ACT` with `requires_confirmation`
without passing another confirmation's `yes` edge: it is the guard V009 relies on. Within one
graph only: an `ACT` in a called subgraph has its own guard (V009 checks each graph).
"""

from engine.graph.analysis.algorithms import reachable
from engine.graph.compiled import CompiledGraph
from engine.graph.spec.nodes.act import ActSpec

CONFIRMED_LABEL = "yes"


def confirmation_gates_write(graph: CompiledGraph, node_id: str) -> bool:
    """True when `node_id` is a confirmation of `graph` whose `yes` leads to a confirmed write,
    and also when it is not a confirmation of `graph` (unknown: the safe side)."""
    node = graph.nodes.get(node_id)
    if node is None or not node.spec.IS_CONFIRMATION:
        return True
    edge = node.edges.get(CONFIRMED_LABEL)
    if edge is None:
        return False
    adjacency = {
        nid: [
            target
            for label, out in other.edges.items()
            if not (other.spec.IS_CONFIRMATION and label == CONFIRMED_LABEL)
            for target in out.targets
            if target in graph.nodes
        ]
        for nid, other in graph.nodes.items()
    }
    after_yes = reachable(adjacency, [t for t in edge.targets if t in graph.nodes])
    specs = (graph.nodes[nid].spec for nid in after_yes)
    return any(isinstance(spec, ActSpec) and spec.requires_confirmation for spec in specs)
