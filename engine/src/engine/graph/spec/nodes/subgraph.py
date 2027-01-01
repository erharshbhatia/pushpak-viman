"""`SUBGRAPH`: push a frame and traverse another graph; its outcomes are edge labels (graph-format
§6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.spec.common import CelSource, CtxPath, ctx_slot
from engine.graph.spec.nodes.base import EdgePolicy, ExprSite, GraphFacts, NodeSpecBase, RefSite
from engine.graph.spec.nodes.registry import register_node_spec

WHOLE_CONTEXT = "ctx"


@register_node_spec
class SubgraphSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "SUBGRAPH"
    PAUSES: ClassVar[bool] = True

    type: Literal["SUBGRAPH"]
    graph: str
    """`id@version`; the version is always pinned (V012)."""
    input: dict[str, CelSource] = Field(default_factory=dict)
    save_as: Literal["ctx"] | CtxPath | None = None
    """`ctx`: outputs are copied to the same-named slots this graph declares; a `ctx.<slot>`
    path: the outputs are saved as one map in that slot."""

    def own_expression_sites(self) -> Iterable[ExprSite]:
        for field, source in self.input.items():
            yield ExprSite(("input", field), source)

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        if self.save_as is None:
            return frozenset()
        if self.save_as != WHOLE_CONTEXT:
            return frozenset({ctx_slot(self.save_as)})
        outputs = facts.subgraph_outputs(self.graph, label) or frozenset()
        return outputs & facts.declared_slots

    def subgraph_ref(self) -> RefSite | None:
        return RefSite(("graph",), self.graph)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        outcomes = facts.subgraph_outcomes(self.graph)
        if outcomes is None:
            return EdgePolicy(any_label=True)
        # Missing outcomes are V012's to report; V016 flags labels that are not outcomes.
        return EdgePolicy(optional=outcomes)
