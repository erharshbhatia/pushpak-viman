"""Data-flow over a graph's labeled edges: definite assignment (V006) and staleness (V010).

- **Definitely assigned** (must-analysis): a `ctx` slot is assigned at a node if every path
  from the entry (and from `defaults.on_prompt_expired` and `defaults.on_human_request`, which
  start empty) writes it first.
  Writes are per edge label (`FETCH` writes on `next`, not on `error`).
- **Possibly stale** (may-analysis): a slot with a declared `freshness` becomes possibly
  stale after any node where the traversal may pause (a question, a wait, a subgraph),
  until it is written again.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from engine.graph.compiled import CompiledGraph
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.base import GraphFacts
from engine.graph.spec.nodes.fetch import FetchSpec
from engine.graph.spec.nodes.subgraph import WHOLE_CONTEXT, SubgraphSpec

type LabeledEdge = tuple[str, str, str]  # (source, label, target)


@dataclass(frozen=True, slots=True)
class RouteEdge:
    source: str
    label: str
    returned_fields: frozenset[str] | None = None


@dataclass(frozen=True, slots=True)
class ToolWriter:
    node: str
    tool: str
    field: str


def tool_writer(
    graph: CompiledGraph, history: tuple[RouteEdge, ...], path: str
) -> ToolWriter | None:
    """Resolve a context read to the last tool writing its field on this route."""
    for edge in reversed(history):
        node_id, label = edge.source, edge.label
        spec = graph.node(node_id).spec
        if isinstance(spec, SubgraphSpec) and spec.save_as == WHOLE_CONTEXT:
            if edge.returned_fields is None:
                return None
            targets = (f"ctx.{name}" for name in edge.returned_fields if name in graph.spec.context)
        else:
            targets = (target for _, target in spec.write_targets())
        overlaps = [
            target for target in targets if _at_or_below(path, target) or _at_or_below(target, path)
        ]
        if not overlaps:
            continue
        if len(overlaps) != 1 or not _at_or_below(path, overlaps[0]):
            return None
        slot = overlaps[0]
        field = path[len(slot) :].lstrip(".")
        if isinstance(spec, FetchSpec) and label == "next":
            call = next(call for call in spec.calls.values() if call.save_as == slot)
            return ToolWriter(node_id, call.tool, field)
        if isinstance(spec, ActSpec) and label == "confirmed":
            return ToolWriter(node_id, spec.tool, field)
        return None
    return None


def _at_or_below(path: str, parent: str) -> bool:
    return path == parent or path.startswith((f"{parent}.", f"{parent}["))


@dataclass(frozen=True, slots=True)
class Dataflow:
    assigned_in: Mapping[str, frozenset[str]]
    stale_in: Mapping[str, frozenset[str]]
    _writes: Mapping[tuple[str, str], frozenset[str]]
    _pausing_fresh: Mapping[str, frozenset[str]]

    def assigned_after(self, node: str, label: str) -> frozenset[str]:
        return self.assigned_in[node] | self._writes.get((node, label), frozenset())

    def stale_after(self, node: str, label: str) -> frozenset[str]:
        base = self.stale_in[node] | self._pausing_fresh.get(node, frozenset())
        return base - self._writes.get((node, label), frozenset())


def labeled_edges(graph: CompiledGraph) -> list[LabeledEdge]:
    return [
        (node_id, label, target)
        for node_id, node in graph.nodes.items()
        for label, edge in node.edges.items()
        for target in edge.targets
        if target in graph.nodes
    ]


def analyze_dataflow(graph: CompiledGraph, facts: GraphFacts, reachable: set[str]) -> Dataflow:
    declared = frozenset(graph.spec.context)
    fresh = frozenset(k for k, v in graph.spec.context.items() if v.freshness is not None)
    edges = [e for e in labeled_edges(graph) if e[0] in reachable and e[2] in reachable]
    writes = {
        (source, label): graph.nodes[source].spec.writes(label, facts) & declared
        for source, label, _ in edges
    }
    pausing = {n: fresh for n in reachable if graph.nodes[n].spec.PAUSES}
    starts = {
        graph.entry,
        *(n for n in (graph.on_prompt_expired, graph.on_human_request) if n is not None),
    }
    incoming: dict[str, list[tuple[str, str]]] = {n: [] for n in reachable}
    for source, label, target in edges:
        incoming[target].append((source, label))

    assigned: dict[str, frozenset[str]] = {
        n: (frozenset() if n in starts else declared) for n in reachable
    }
    stale: dict[str, frozenset[str]] = {n: frozenset() for n in reachable}
    changed = True
    while changed:
        changed = False
        for node in reachable:
            if node not in starts and incoming[node]:
                new_assigned = frozenset.intersection(
                    *(assigned[s] | writes[(s, label)] for s, label in incoming[node])
                )
                if new_assigned != assigned[node]:
                    assigned[node] = new_assigned
                    changed = True
            new_stale = frozenset().union(
                *(
                    (stale[s] | pausing.get(s, frozenset())) - writes[(s, label)]
                    for s, label in incoming[node]
                )
            )
            if new_stale != stale[node]:
                stale[node] = new_stale
                changed = True
    return Dataflow(assigned, stale, writes, pausing)
