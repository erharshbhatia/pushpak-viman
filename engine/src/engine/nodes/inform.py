"""`INFORM`: send a message and continue (graph-format §6.4)."""

from typing import ClassVar

from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.inform import InformSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.ports import RenderError
from engine.nodes.results import Fail, Follow, NodeResult


@register_node
class InformExecutor:
    spec: ClassVar[type[NodeSpecBase]] = InformSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, InformSpec)
        message = ctx.render(node.message)
        if isinstance(message, RenderError):
            return Fail(message.fail_reason(f"response '{node.message}'"))
        return Follow("next", messages=(message,))
