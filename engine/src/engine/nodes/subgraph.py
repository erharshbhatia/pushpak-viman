"""`SUBGRAPH`: push a frame for another graph; its outcome selects this node's edge.

First visit: evaluate `input` and ask the walker to enter the subgraph. When the subgraph's
`COMPLETE` pops back, this node is visited again with `ctx.returned` and maps the outputs by
`save_as`: `ctx` copies outputs to same-named slots this graph declares (others dropped);
`ctx.<slot>` saves them as one map; no `save_as` drops them (graph-format §6.4).

A carried start value passed by a plain `ctx.<slot>` input is handed over once: on return the
caller's slot is marked used, so routing back into the subgraph asks its question instead of
skipping or confirming the same value again.
"""

from dataclasses import replace
from typing import ClassVar

from engine.domain.facts import Fact
from engine.domain.traversal import SubgraphReturn
from engine.expr.unknown import Unknown, Value
from engine.graph.compiled import site_key
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.subgraph import WHOLE_CONTEXT, SubgraphSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Enter, Follow, NodeResult


@register_node
class SubgraphExecutor:
    spec: ClassVar[type[NodeSpecBase]] = SubgraphSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, SubgraphSpec)
        if ctx.returned is None:
            return Enter(node.graph, _inputs(node, ctx))
        return _follow_outcome(node, ctx, ctx.returned)


def _inputs(node: SubgraphSpec, ctx: NodeContext) -> dict[str, Fact]:
    inputs: dict[str, Fact] = {}
    for name in node.input:
        expr = ctx.node.expr(site_key(("input", name)))
        path = expr.analysis.simple_path
        if path is not None and len(path) == 2 and path[0] == "ctx":
            slot = str(path[1])
            fact = ctx.facts.get(slot)
            if fact is not None and ctx.is_fresh(slot):
                inputs[name] = fact
            continue
        value = ctx.evaluate_expr(expr)
        if not isinstance(value, Unknown):
            inputs[name] = ctx.new_fact(f"ctx.{name}", value)
    return inputs


def _follow_outcome(node: SubgraphSpec, ctx: NodeContext, returned: SubgraphReturn) -> Follow:
    output: dict[str, Value] = {name: fact.value for name, fact in returned.output.items()}
    writes: dict[str, Fact | None] = _handed_over(node, ctx)
    if node.save_as == WHOLE_CONTEXT:
        declared = ctx.graph.spec.context
        writes |= {f"ctx.{n}": fact for n, fact in returned.output.items() if n in declared}
    elif node.save_as is not None:
        writes[node.save_as] = ctx.new_fact(node.save_as, dict(output))
    return Follow(returned.outcome, writes=writes, output=dict(output))


def _handed_over(node: SubgraphSpec, ctx: NodeContext) -> dict[str, Fact | None]:
    """The caller's carried, unused facts this node passed by plain path, marked used."""
    marked: dict[str, Fact | None] = {}
    for name in node.input:
        path = ctx.node.expr(site_key(("input", name))).analysis.simple_path
        if path is None or len(path) != 2 or path[0] != "ctx":
            continue
        slot = str(path[1])
        fact = ctx.facts.get(slot)
        carried = fact.provenance.carried if fact is not None else None
        if fact is None or carried is None or carried.used:
            continue
        used = replace(fact.provenance, carried=replace(carried, used=True))
        marked[f"ctx.{slot}"] = Fact(fact.value, used)
    return marked
