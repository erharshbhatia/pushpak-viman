"""Pure helpers for the frame stack: applying writes to `ctx` and choosing an edge target."""

from collections.abc import Callable, Mapping

from engine.domain.facts import Fact
from engine.domain.values import JsonValue, encode_value
from engine.expr.port import CompiledExpr
from engine.expr.unknown import UNKNOWN, Unknown, Value
from engine.graph.compiled import CompiledEdge


def apply_writes(ctx: Mapping[str, Fact], writes: Mapping[str, Fact | None]) -> dict[str, Fact]:
    """A new `ctx` with `writes` applied. `ctx.a` replaces slot `a`; `ctx.a.b` sets field `b`
    of slot `a`'s map value (taking the write's provenance); None clears."""
    updated = dict(ctx)
    for path, fact in writes.items():
        parts = path.split(".")[1:]
        slot = parts[0]
        if len(parts) == 1:
            if fact is None:
                updated.pop(slot, None)
            else:
                updated[slot] = fact
            continue
        current = updated.get(slot)
        if fact is None:
            if current is not None:
                cleared = _set_nested(current.value, parts[1:], None, clear=True)
                updated[slot] = Fact(cleared, current.provenance)
            continue
        base = current.value if current is not None else None
        updated[slot] = Fact(_set_nested(base, parts[1:], fact.value, clear=False), fact.provenance)
    return updated


def _set_nested(base: Value, keys: list[str], value: Value, *, clear: bool) -> Value:
    mapping: dict[str, Value | Unknown] = dict(base) if isinstance(base, dict) else {}
    head, rest = keys[0], keys[1:]
    if rest:
        child = mapping.get(head)
        mapping[head] = _set_nested(
            child if not isinstance(child, Unknown) else None, rest, value, clear=clear
        )
    elif clear:
        mapping.pop(head, None)
    else:
        mapping[head] = value
    return mapping


def choose_target(
    edge: CompiledEdge, evaluate: Callable[[CompiledExpr], Value | Unknown]
) -> str | Unknown | None:
    """The first branch whose guard holds (the unguarded last branch is the default).
    `UNKNOWN` if a guard evaluates to `UNKNOWN` before any holds; None if nothing matched."""
    for branch in edge.branches:
        if branch.guard is None:
            return branch.target
        verdict = evaluate(branch.guard)
        if isinstance(verdict, Unknown):
            return UNKNOWN
        if verdict is True:
            return branch.target
    return None


def encode_writes(writes: Mapping[str, Fact | None]) -> dict[str, JsonValue]:
    return {
        path: None if fact is None else encode_value(fact.value) for path, fact in writes.items()
    }
