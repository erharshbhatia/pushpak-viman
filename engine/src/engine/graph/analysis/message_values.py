"""Message values: customer-given values a workflow reads from
the message itself rather than asking for them.

A message value is a `SET` assignment to a `ctx` slot declared with source `CUSTOMER` whose
expression reads the message (`turn.text`) and can yield more than fixed literals (one that
only picks a code from the message is a classification, not a value). Detected statically
from the expression; pure, no run data. The value reading (`conversation.value_reading`) may
find a value for one with a pattern; the `SET` uses it once only when its own expression
yields nothing (`engine.nodes.set`).

A slot's own declared `pattern` is its form; otherwise a slot written by a `COLLECT` of the
same graph lends that question's pattern to the message
value, so a placed value meets the same check a typed answer would.
"""

import re
from dataclasses import dataclass

from engine.domain.facts import FactSource
from engine.expr.port import OperandKind
from engine.graph.compiled import CompiledGraph, CompiledNode, site_key
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.nodes.collect import CollectSpec
from engine.graph.spec.nodes.set import SetSpec

READS_MESSAGE = re.compile(r"(?<![\w.])turn\.text\b")
VALUE_MARK = "#"
"""Separates the node's question key from the slot in a message value's key."""

EXCLUDED_WORDS = frozenset(
    {"otp", "secret", "password", "passcode", "pin", "consent", "login", "confirm", "confirmation"}
)
"""Name parts of a slot the value reading never fills (sign-in, one-time codes, secrets,
consent, confirmations; generic words)."""


def excluded_slot(name: str) -> bool:
    return any(part in EXCLUDED_WORDS for part in re.split(r"[^a-z0-9]+", name.lower()))


@dataclass(frozen=True, slots=True)
class MessageValue:
    node_id: str
    slot: str
    slot_type: str
    pattern: str | None
    pii: bool
    describe: str | None = None


def message_value_key(question_key: str, slot: str) -> str:
    """`<graph id>/<node id>#<slot>`: how a placed value names the assignment it fills."""
    return f"{question_key}{VALUE_MARK}{slot}"


def reads_message(source: object) -> bool:
    return READS_MESSAGE.search(str(source)) is not None


def message_values(graph: CompiledGraph, node_id: str) -> tuple[MessageValue, ...]:
    """The message values a node assigns (none unless it is a `SET`)."""
    node = graph.nodes.get(node_id)
    spec = node.spec if node is not None else None
    if node is None or not isinstance(spec, SetSpec):
        return ()
    found: list[MessageValue] = []
    for path, source in spec.set.items():
        slot = ctx_slot(path)
        declared = graph.spec.context.get(slot)
        if declared is None or declared.source is not FactSource.CUSTOMER:
            continue
        if not reads_message(source) or _yields_only_literals(node, path):
            continue
        found.append(
            MessageValue(
                node_id=node_id,
                slot=slot,
                slot_type=declared.type,
                pattern=declared.pattern or _collect_pattern(graph, slot),
                pii=declared.pii,
                describe=declared.describe,
            )
        )
    return tuple(found)


_LITERALS = frozenset({OperandKind.STRING, OperandKind.NUMBER, OperandKind.BOOL, OperandKind.NULL})


def _yields_only_literals(node: CompiledNode, path: str) -> bool:
    """The expression only reads the message to pick a fixed code (every outcome a literal):
    a classification, not a value the customer gave, so there is nothing to place."""
    expr = node.exprs.get(site_key(("set", path)))
    outcomes = expr.analysis.outcomes if expr is not None else ()
    return bool(outcomes) and all(o.kind in _LITERALS for o in outcomes)


def _collect_pattern(graph: CompiledGraph, slot: str) -> str | None:
    for node in graph.nodes.values():
        spec = node.spec
        if isinstance(spec, CollectSpec) and ctx_slot(spec.save_as) == slot and spec.slot.pattern:
            return spec.slot.pattern
    return None


def fits(value: MessageValue, text: str) -> bool:
    """The value meets the slot's borrowed pattern (any non-empty text when none)."""
    if not text.strip():
        return False
    if value.pattern is None:
        return True
    try:
        return re.fullmatch(value.pattern, text) is not None
    except re.error:
        return False
