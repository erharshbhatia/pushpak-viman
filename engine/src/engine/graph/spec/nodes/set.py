"""`SET`: compute values into `ctx` (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from pydantic import Field

from engine.graph.positions import YamlPath
from engine.graph.spec.common import CelSource, CtxPath, ctx_slot
from engine.graph.spec.nodes.base import EdgePolicy, ExprSite, GraphFacts, NodeSpecBase, edge_policy
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class SetSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "SET"

    type: Literal["SET"]
    set: dict[CtxPath, CelSource] = Field(min_length=1)

    def own_expression_sites(self) -> Iterable[ExprSite]:
        for path, source in self.set.items():
            yield ExprSite(("set", path), source)

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        return frozenset(ctx_slot(path) for path in self.set) if label == "next" else frozenset()

    def write_targets(self) -> Iterable[tuple[YamlPath, str]]:
        return tuple((("set", path), path) for path in self.set)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("next",))
