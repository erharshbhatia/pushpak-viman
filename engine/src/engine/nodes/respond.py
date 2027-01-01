"""`RESPOND`: reply to the customer and continue. The executor renders the response template (or an
`LLM_PHRASED` response's fallback); the response composer takes over composition."""

from typing import ClassVar

from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.respond import RespondSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.ports import RenderError
from engine.nodes.results import Fail, Follow, NodeResult


@register_node
class RespondExecutor:
    spec: ClassVar[type[NodeSpecBase]] = RespondSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, RespondSpec)
        message = ctx.render(node.message)
        if isinstance(message, RenderError):
            return Fail(message.fail_reason(f"response '{node.message}'"))
        return Follow("next", messages=(message,))
