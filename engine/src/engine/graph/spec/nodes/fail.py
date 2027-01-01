"""`FAIL`: a sink for states that should not happen (graph-format §6.4)."""

from collections.abc import Iterable
from typing import ClassVar, Literal

from engine.graph.spec.common import CelSource
from engine.graph.spec.nodes.base import ExprSite, NodeSpecBase
from engine.graph.spec.nodes.registry import register_node_spec


@register_node_spec
class FailSpec(NodeSpecBase):
    NODE_TYPE: ClassVar[str] = "FAIL"
    IS_SINK: ClassVar[bool] = True

    type: Literal["FAIL"]
    reason: CelSource

    def own_expression_sites(self) -> Iterable[ExprSite]:
        yield ExprSite(("reason",), self.reason)
