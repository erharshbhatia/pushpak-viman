"""Small conversions executors share: durations, labels, truthiness of evaluated values."""

from collections.abc import Mapping
from datetime import timedelta

from engine.expr.functions import DURATION_LITERAL, parse_duration
from engine.expr.unknown import UNKNOWN, Unknown, Value


def as_duration(value: Value | Unknown) -> timedelta | None:
    """A duration from an evaluated expression: a `timedelta`, a literal like `15m`, or a
    number of seconds. None if the value is `UNKNOWN` or not a duration."""
    if isinstance(value, timedelta):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return timedelta(seconds=value)
    if isinstance(value, str) and DURATION_LITERAL.match(value):
        return parse_duration(value)
    return None


def as_label(value: Value | Unknown) -> str | None:
    """An edge label from a `switch` value (strings as-is, booleans as `true`/`false`)."""
    if isinstance(value, Unknown) or value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str | int):
        return str(value)
    return None


def as_text(value: Value | Unknown) -> str:
    return "UNKNOWN" if isinstance(value, Unknown) else str(value)


def lookup(
    variables: Mapping[str, Value | Unknown], path: tuple[str | int, ...]
) -> Value | Unknown:
    """Read a variable path (`("ctx", "lock", "count")`) from activation variables; anything
    absent or of the wrong shape is `UNKNOWN` (used to record what a policy read)."""
    current: Value | Unknown = variables.get(str(path[0]), UNKNOWN)
    for part in path[1:]:
        if (
            isinstance(part, int)
            and isinstance(current, list)
            and -len(current) <= part < len(current)
        ):
            current = current[part]
        elif isinstance(part, str) and isinstance(current, dict):
            current = current.get(part, UNKNOWN)
        else:
            return UNKNOWN
    return current
