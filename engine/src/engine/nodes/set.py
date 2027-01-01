"""`SET`: compute values into `ctx` (graph-format §6.4). All right-hand sides read the
context as it was before the node, so assignments are simultaneous.

A message value (`graph.analysis.message_values`: a `CUSTOMER` slot set
from an expression reading `turn.text`) whose expression yields nothing takes the value the
value reading found for it (`conversation.value_reading`), once: checked again by the slot's
borrowed pattern, saved with source `CUSTOMER` and carried origin `PLACEMENT` marked used. It is
recorded in the visit audit with its masked label, never said to the customer.
A value the expression computes is never replaced; verification after the
`SET` is unchanged."""

from dataclasses import replace
from typing import ClassVar

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource
from engine.domain.values import JsonValue
from engine.expr.unknown import Unknown, Value
from engine.graph.analysis.message_values import MessageValue, fits, message_values
from engine.graph.compiled import site_key
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.set import SetSpec
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.results import Follow, NodeResult


@register_node
class SetExecutor:
    spec: ClassVar[type[NodeSpecBase]] = SetSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, SetSpec)
        values = {path: ctx.evaluate(site_key(("set", path))) for path in node.set}
        writes: dict[str, Fact | None] = {
            path: None if isinstance(value, Unknown) else ctx.new_fact(path, value)
            for path, value in values.items()
        }
        used: list[JsonValue] = []
        labels: dict[str, JsonValue] = {}
        for value in message_values(ctx.graph, ctx.node.id):
            path = next(p for p in node.set if ctx_slot(p) == value.slot)
            if not _empty(values[path]):
                continue
            placed = _placed(ctx, path, value)
            if placed is not None:
                fact, label = placed
                writes[path] = fact
                used.append(value.slot)
                labels[value.slot] = label
        audit: dict[str, JsonValue] = (
            {"placed_values": used, "placed_labels": labels} if used else {}
        )
        return Follow("next", writes=writes, audit=audit)


def _empty(value: Value | Unknown) -> bool:
    return isinstance(value, Unknown) or value in (None, "")


def _placed(ctx: NodeContext, path: str, value: MessageValue) -> tuple[Fact, str] | None:
    found = ctx.placed(value.slot)
    if found is None or not fits(value, found.value):
        return None
    held = ctx.facts.get(value.slot)
    carried = held.provenance.carried if held is not None else None
    if carried is not None and carried.origin is CarriedFrom.PLACEMENT and carried.ref == found.key:
        return None  # used once: a later visit keeps what the workflow computes
    fact = ctx.new_fact(path, found.value, source=FactSource.CUSTOMER)
    mark = Carried(origin=CarriedFrom.PLACEMENT, ref=found.key, used=True)
    return Fact(found.value, replace(fact.provenance, carried=mark)), found.label
