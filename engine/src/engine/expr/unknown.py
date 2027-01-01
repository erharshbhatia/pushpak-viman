"""The `UNKNOWN` value and its three-valued logic (graph-format §5.2).

A missing field, a stale fact, or an `UNKNOWN` input makes an expression `UNKNOWN`; it never
silently becomes `false`. `&&` and `||` short-circuit only where the result is already decided:

| a        | b        | a && b   | a \\|\\| b |
| -------- | -------- | -------- | -------- |
| false    | UNKNOWN  | false    | UNKNOWN  |
| true     | UNKNOWN  | UNKNOWN  | true     |
| UNKNOWN  | UNKNOWN  | UNKNOWN  | UNKNOWN  |

`!UNKNOWN` and any comparison or arithmetic with `UNKNOWN` is `UNKNOWN`. The CEL adapter gets
these semantics from CEL's commutative error absorption; the helpers below state the same
rules for Python code that combines already-evaluated results (e.g. policy evaluation).
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import TypeGuard


@dataclass(frozen=True, slots=True)
class Unknown:
    """A value that cannot be known: missing, stale, or derived from another `Unknown`.

    All instances compare equal, so `result == UNKNOWN` works whatever the `reason`.
    """

    reason: str = ""

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Unknown)

    def __hash__(self) -> int:
        return hash(Unknown)

    def __bool__(self) -> bool:
        raise TypeError("UNKNOWN has no truth value; test it with is_unknown() first")

    def __repr__(self) -> str:
        return f"UNKNOWN({self.reason})" if self.reason else "UNKNOWN"


UNKNOWN = Unknown()

type Value = (
    bool
    | int
    | float
    | Decimal
    | str
    | datetime
    | timedelta
    | list[Value | Unknown]
    | dict[str, Value | Unknown]
    | None
)
"""A plain, vendor-neutral expression value (what activations hold and evaluation returns)."""

type Truth = bool | Unknown


def is_unknown(value: object) -> TypeGuard[Unknown]:
    return isinstance(value, Unknown)


def and3(left: Truth, right: Truth) -> Truth:
    """Three-valued AND: `false` wins, otherwise any `UNKNOWN` makes the result `UNKNOWN`."""
    if left is False or right is False:
        return False
    if is_unknown(left) or is_unknown(right):
        return UNKNOWN
    return True


def or3(left: Truth, right: Truth) -> Truth:
    """Three-valued OR: `true` wins, otherwise any `UNKNOWN` makes the result `UNKNOWN`."""
    if left is True or right is True:
        return True
    if is_unknown(left) or is_unknown(right):
        return UNKNOWN
    return False


def not3(value: Truth) -> Truth:
    """Three-valued NOT: `!UNKNOWN` is `UNKNOWN`."""
    if is_unknown(value):
        return UNKNOWN
    return not value
