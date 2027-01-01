"""`WAIT_TIMER`: a durable delay (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from engine.graph.spec.common import DurationOrExpr, duration_source
from engine.graph.spec.nodes.base import (
    TURN,
    EdgePolicy,
    ExprSite,
    GraphFacts,
    NodeSpecBase,
    edge_policy,
)
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class WaitTimerSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "WAIT_TIMER"
    IS_WAIT: ClassVar[bool] = True
    PAUSES: ClassVar[bool] = True

    type: Literal["WAIT_TIMER"]
    duration: DurationOrExpr

    def own_expression_sites(self) -> Iterable[ExprSite]:
        yield ExprSite(("duration",), duration_source(self.duration))

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return edge_policy(required=("next",), optional=(TURN,))
