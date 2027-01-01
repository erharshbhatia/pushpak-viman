"""`FAIL`: a sink for states that should not happen; the traversal ends `FAILED`."""

from typing import ClassVar

from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.fail import FailSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Fail, NodeResult
from engine.nodes.values import as_text


@register_node
class FailExecutor:
    spec: ClassVar[type[NodeSpecBase]] = FailSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        spec_as(spec, FailSpec)
        return Fail(as_text(ctx.evaluate("reason")))
