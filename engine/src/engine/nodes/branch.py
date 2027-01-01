"""`BRANCH`: route by guards on `next` (the walker picks the first guard that holds) or by
the value of `switch` (the value is the edge label; `default` otherwise)."""

from typing import ClassVar

from engine.expr.unknown import Unknown
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.branch import DEFAULT, BranchSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Follow, NodeResult
from engine.nodes.values import as_label

UNKNOWN_LABEL = "unknown"


@register_node
class BranchExecutor:
    spec: ClassVar[type[NodeSpecBase]] = BranchSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, BranchSpec)
        if node.switch is None:
            return Follow("next")
        value = ctx.evaluate("switch")
        if isinstance(value, Unknown):
            return Follow(UNKNOWN_LABEL)
        label = as_label(value)
        if label is not None and label in ctx.node.edges:
            return Follow(label, output=value)
        return Follow(DEFAULT, output=value)
