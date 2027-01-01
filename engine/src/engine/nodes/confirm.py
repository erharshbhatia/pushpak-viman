"""`CONFIRM`: a yes/no question with two buttons; clear free-text yes/no is understood;
anything else is asked again (graph-format §6.4)."""

from typing import ClassVar

from engine.domain.outcome import ChoiceOption
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.confirm import ConfirmSpec
from engine.nodes.answers import NO, YES, read_yes_no
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.dialogue import ask
from engine.nodes.results import Follow, NodeResult

OPTIONS = (ChoiceOption(id=YES, label="Yes"), ChoiceOption(id=NO, label="No"))


@register_node
class ConfirmExecutor:
    spec: ClassVar[type[NodeSpecBase]] = ConfirmSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, ConfirmSpec)
        if ctx.answer is not None:
            decision = read_yes_no(ctx.answer)
            if decision is not None:
                return Follow(decision, output=decision == YES)
        return ask(ctx, node.prompt, attempt=ctx.attempt + 1, options=OPTIONS)
