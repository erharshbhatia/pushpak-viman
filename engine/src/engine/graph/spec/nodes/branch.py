"""`BRANCH`: route by guards on `next`, or by the value of `switch` (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from engine.graph.spec.common import CelSource
from engine.graph.spec.nodes.base import (
    EdgePolicy,
    ExprKind,
    ExprSite,
    GraphFacts,
    NodeSpecBase,
    edge_policy,
)
from engine.graph.spec.nodes.registry import register_node_spec

DEFAULT = "default"


@register_node_spec
class BranchSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "BRANCH"
    BOUNDS_BY_GUARD: ClassVar[bool] = True

    type: Literal["BRANCH"]
    switch: CelSource | None = None

    def own_expression_sites(self) -> Iterable[ExprSite]:
        if self.switch is not None:
            yield ExprSite(("switch",), self.switch, ExprKind.CONDITION)

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        if self.switch is not None:
            return EdgePolicy(required=frozenset({DEFAULT}), any_label=True)
        return edge_policy(required=("next",))
