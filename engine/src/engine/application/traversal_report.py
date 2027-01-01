"""`TraversalReport`: a traversal's audit trail for `rengine traversal show`.

Reads the visit log, tool calls, decisions, and model calls of one traversal (bounded pages). Values
are left as stored (PII is redacted at write time by the mappers and adapters). Given the loaded
graphs, it also names each visited node by its display title.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from engine.domain.decision import Decision
from engine.domain.model_call import ModelCall
from engine.domain.tool_call import ToolCallRecord
from engine.domain.traversal import Traversal, TraversalId
from engine.domain.visit import NodeVisit
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.persistence.ports.uow import UnitOfWorkFactory

MAX_ROWS = 500

type NodeKey = tuple[str, int, str]
"""(graph id, graph version, node id)."""


class LoadedGraphs(Protocol):
    def get(self, ref: GraphRef | str) -> CompiledGraph | None: ...


@dataclass(frozen=True, slots=True, kw_only=True)
class TraversalReport:
    traversal: Traversal
    visits: tuple[NodeVisit, ...]
    tool_calls: tuple[ToolCallRecord, ...]
    decisions: tuple[Decision, ...]
    model_calls: tuple[ModelCall, ...]
    node_titles: Mapping[NodeKey, str] = field(default_factory=dict)
    """Display titles of the visited nodes that have one."""

    def title_of(self, visit: NodeVisit) -> str | None:
        return self.node_titles.get((visit.graph_id, visit.graph_version, visit.node_id))


async def load_traversal_report(
    uow_factory: UnitOfWorkFactory, traversal_id: TraversalId, graphs: LoadedGraphs | None = None
) -> TraversalReport | None:
    async with uow_factory() as uow:
        traversal = await uow.traversals.get(traversal_id)
        if traversal is None:
            return None
        visits = await uow.node_visits.list_for_traversal(traversal_id, limit=MAX_ROWS)
        calls = await uow.tool_calls.list_for_traversal(traversal_id, limit=MAX_ROWS)
        decisions = await uow.decisions.list_for_traversal(traversal_id, limit=MAX_ROWS)
        models = await uow.model_calls.list_for_traversal(traversal_id, limit=MAX_ROWS)
    return TraversalReport(
        traversal=traversal,
        visits=visits.items,
        tool_calls=calls.items,
        decisions=decisions.items,
        model_calls=models.items,
        node_titles=node_titles(graphs, visits.items) if graphs is not None else {},
    )


def node_titles(graphs: LoadedGraphs, visits: Iterable[NodeVisit]) -> dict[NodeKey, str]:
    """The titles of the visited nodes, from the graph versions they ran in (when loaded)."""
    titles: dict[NodeKey, str] = {}
    for visit in visits:
        key = (visit.graph_id, visit.graph_version, visit.node_id)
        if key in titles:
            continue
        graph = graphs.get(GraphRef(visit.graph_id, visit.graph_version))
        node = graph.nodes.get(visit.node_id) if graph is not None else None
        if node is not None and node.spec.title is not None:
            titles[key] = node.spec.title
    return titles
