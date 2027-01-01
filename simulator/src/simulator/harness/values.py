"""Traversal `ctx` values as the plain JSON `tests.yaml` compares against (graph-format §12).

Decimals become strings (`"7400.00"`), datetimes ISO text, durations seconds;
`UNKNOWN` and unset paths are `MISSING`. Values are read as stored, regardless of freshness:
a scenario checks what the graph saved, not what a later expression would see.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from pydantic import JsonValue

from engine.domain.facts import Fact
from engine.expr.unknown import Unknown, Value
from simulator.probe import MISSING, Missing


def to_json(value: Value | Unknown) -> JsonValue | Missing:
    if isinstance(value, Unknown):
        return MISSING
    if isinstance(value, str):
        return str.__str__(value)  # a StrEnum member compares as its plain value
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, list):
        return [_json_or_none(item) for item in value]
    return {key: _json_or_none(item) for key, item in value.items()}


def read_path(frames: Sequence[Mapping[str, Fact]], path: str) -> JsonValue | Missing:
    """The value at `path` (`order.reference_id`) in the first frame `ctx` that has it,
    searching from the top frame down to the root."""
    slot, _, rest = path.partition(".")
    for ctx in frames:
        fact = ctx.get(slot)
        if fact is None:
            continue
        found = _descend(fact.value, rest.split(".") if rest else [])
        if not isinstance(found, Missing):
            return found
    return MISSING


def _descend(value: Value | Unknown, keys: list[str]) -> JsonValue | Missing:
    current: Value | Unknown = value
    for key in keys:
        if isinstance(current, dict) and key in current:
            current = current[key]
        elif isinstance(current, list) and key.isdigit() and int(key) < len(current):
            current = current[int(key)]
        else:
            return MISSING
    return to_json(current)


def _json_or_none(value: Value | Unknown) -> JsonValue:
    converted = to_json(value)
    return None if isinstance(converted, Missing) else converted
