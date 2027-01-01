"""`COMPLETE`: a sink. At the root it ends the traversal; in a subgraph its outcome and
outputs return to the caller's `SUBGRAPH` node (graph-format §6.4)."""

from typing import ClassVar

from engine.domain.facts import Fact
from engine.expr.unknown import Unknown
from engine.graph.compiled import site_key
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.complete import CompleteSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Complete, NodeResult


@register_node
class CompleteExecutor:
    spec: ClassVar[type[NodeSpecBase]] = CompleteSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, CompleteSpec)
        output: dict[str, Fact] = {}
        for name in node.output:
            fact = _output_fact(ctx, name)
            if fact is not None:
                output[name] = fact
        return Complete(node.outcome, output, chat_status=node.chat_status)


def _output_fact(ctx: NodeContext, name: str) -> Fact | None:
    """An output that is a plain `ctx.<slot>` keeps that fact's provenance (an enterprise
    value stays an enterprise value in the caller); anything else is computed here."""
    expr = ctx.node.expr(site_key(("output", name)))
    path = expr.analysis.simple_path
    if path is not None and len(path) == 2 and path[0] == "ctx":
        slot = str(path[1])
        fact = ctx.facts.get(slot)
        return fact if fact is not None and ctx.is_fresh(slot) else None
    value = ctx.evaluate_expr(expr)
    if isinstance(value, Unknown):
        return None
    return ctx.new_fact(f"ctx.{name}", value)
