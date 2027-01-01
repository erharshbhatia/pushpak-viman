"""Custom expression functions (graph-format §5.3) and the registry that holds them.

Functions are plain Python over vendor-neutral values (`Value`), so connector packages can
register their own without touching the CEL binding: a dotted name such as
`acme.is_customer_id` is called as `acme.is_customer_id(s)` in a graph (the prefix is the
connector package's namespace). A function returns `UNKNOWN` when its result can't be known.
"""

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from engine.domain.errors import EngineError
from engine.expr.unknown import UNKNOWN, Unknown, Value

type FunctionImpl = Callable[..., Value | Unknown]

_NAME = re.compile(r"^(?:[a-z][a-z0-9_]*\.)?[a-z_][a-zA-Z0-9_]*$")


class FunctionRegistrationError(EngineError):
    """A function name is malformed or already registered."""


@dataclass(frozen=True, slots=True)
class ExprFunction:
    """One registered function: its graph-visible name, arity, and implementation.

    `may_return_unknown` marks functions whose result can be `UNKNOWN` for known inputs
    (e.g. `first([])`); validation V010 uses it.
    """

    name: str
    impl: FunctionImpl
    arity: int
    may_return_unknown: bool = False
    doc: str = ""

    @property
    def namespace(self) -> str | None:
        head, dot, _ = self.name.partition(".")
        return head if dot else None


class FunctionRegistry:
    """Functions available to graph expressions. Filled at bootstrap; read-only afterwards."""

    def __init__(self, functions: Sequence[ExprFunction] = ()) -> None:
        self._functions: dict[str, ExprFunction] = {}
        for function in functions:
            self.register(function)

    def register(self, function: ExprFunction) -> None:
        if not _NAME.match(function.name):
            raise FunctionRegistrationError(
                f"function name {function.name!r} must be 'name' or 'namespace.name'"
            )
        if function.name in self._functions:
            raise FunctionRegistrationError(f"function {function.name!r} is already registered")
        self._functions[function.name] = function

    def function(
        self, name: str, *, arity: int, may_return_unknown: bool = False
    ) -> Callable[[FunctionImpl], FunctionImpl]:
        """Decorator form of `register`."""

        def decorate(impl: FunctionImpl) -> FunctionImpl:
            self.register(
                ExprFunction(
                    name=name,
                    impl=impl,
                    arity=arity,
                    may_return_unknown=may_return_unknown,
                    doc=impl.__doc__ or "",
                )
            )
            return impl

        return decorate

    def get(self, name: str) -> ExprFunction | None:
        return self._functions.get(name)

    def names(self) -> frozenset[str]:
        return frozenset(self._functions)

    def namespaces(self) -> frozenset[str]:
        return frozenset(f.namespace for f in self._functions.values() if f.namespace)

    def __iter__(self) -> Iterator[ExprFunction]:
        return iter(self._functions.values())

    def merged(self, other: "FunctionRegistry") -> "FunctionRegistry":
        return FunctionRegistry([*self, *other])


# --- built-in graph functions (graph-format §5.3) ---------------------------------------

_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ns|us|ms|s|m|h|d)")
_DURATION_UNITS: Mapping[str, timedelta] = {
    "ns": timedelta(microseconds=0.001),
    "us": timedelta(microseconds=1),
    "ms": timedelta(milliseconds=1),
    "s": timedelta(seconds=1),
    "m": timedelta(minutes=1),
    "h": timedelta(hours=1),
    "d": timedelta(days=1),
}
DURATION_LITERAL = re.compile(r"^(?:\d+(?:\.\d+)?(?:ns|us|ms|s|m|h|d))+$")
MASK = "••••"


def parse_duration(text: str) -> timedelta:
    """`30s`, `15m`, `2h`, `3d`, or combinations such as `1h30m`. Raises `ValueError`."""
    if not DURATION_LITERAL.match(text):
        raise ValueError(f"invalid duration {text!r}; use e.g. 30s, 15m, 2h, 3d")
    total = timedelta()
    for amount, unit in _DURATION_PART.findall(text):
        total += _DURATION_UNITS[unit] * float(amount)
    return total


def _require_list(value: Value | Unknown, function: str) -> list[Value | Unknown]:
    if not isinstance(value, list):
        raise TypeError(f"{function}() expects a list")
    return value


def _number(value: Value | Unknown, function: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise TypeError(f"{function}() expects numbers")
    return Decimal(str(value)) if isinstance(value, float) else Decimal(value)


def count(items: Value | Unknown) -> Value | Unknown:
    """Number of items in a list or map (length of a string)."""
    if isinstance(items, list | dict | str):
        return len(items)
    raise TypeError("count() expects a list, map, or string")


def first(items: Value | Unknown) -> Value | Unknown:
    """The first item, or `UNKNOWN` for an empty list."""
    values = _require_list(items, "first")
    return values[0] if values else Unknown("first() of an empty list")


def last(items: Value | Unknown) -> Value | Unknown:
    """The last item, or `UNKNOWN` for an empty list."""
    values = _require_list(items, "last")
    return values[-1] if values else Unknown("last() of an empty list")


def sort_by(items: Value | Unknown, field: Value | Unknown) -> Value | Unknown:
    """A copy of a list of maps sorted ascending by `field`; `UNKNOWN` if any item lacks it."""
    values = _require_list(items, "sort_by")
    if not isinstance(field, str):
        raise TypeError("sort_by() expects a field name")
    keyed: list[tuple[tuple[int, Decimal | str], Value | Unknown]] = []
    for item in values:
        if not isinstance(item, dict):
            raise TypeError("sort_by() expects a list of maps")
        key = item.get(field, UNKNOWN)
        if isinstance(key, Unknown):
            return Unknown(f"sort_by(): an item has no {field!r}")
        keyed.append((_sort_key(key), item))
    keyed.sort(key=lambda pair: pair[0])
    return [item for _, item in keyed]


def _sort_key(value: Value) -> tuple[int, Decimal | str]:
    if isinstance(value, bool) or value is None:
        raise TypeError("sort_by() sorts by numbers, text, times, or durations")
    if isinstance(value, int | float | Decimal):
        return (0, _number(value, "sort_by"))
    if isinstance(value, str):
        return (1, value)
    if isinstance(value, datetime):
        return (2, Decimal(str(value.timestamp())))
    if isinstance(value, timedelta):
        return (3, Decimal(str(value.total_seconds())))
    raise TypeError("sort_by() sorts by numbers, text, times, or durations")


def pct_change(new: Value | Unknown, old: Value | Unknown) -> Value | Unknown:
    """Percentage change from `old` to `new`; `UNKNOWN` if `old` is 0."""
    new_value, old_value = _number(new, "pct_change"), _number(old, "pct_change")
    if old_value == 0:
        return Unknown("pct_change() from 0")
    return float((new_value - old_value) / old_value * 100)


def within(a: Value | Unknown, b: Value | Unknown, pct: Value | Unknown) -> Value | Unknown:
    """True if `a` is within `pct` percent of `b` (inclusive)."""
    a_value, b_value = _number(a, "within"), _number(b, "within")
    pct_value = _number(pct, "within")
    if pct_value < 0:
        raise ValueError("within() expects a non-negative percentage")
    return abs(a_value - b_value) <= abs(b_value) * pct_value / 100


def duration(value: Value | Unknown) -> Value | Unknown:
    """A duration from `15m`-style text (CEL's `duration()` plus days, `3d`)."""
    if isinstance(value, timedelta):
        return value
    if not isinstance(value, str):
        raise TypeError("duration() expects text such as '15m'")
    return parse_duration(value)


def mask(value: Value | Unknown, keep_last: Value | Unknown) -> Value | Unknown:
    """`••••` followed by the last `keep_last` characters (only `••••` if the text is short).

    The mask has a fixed width so the value's length is not revealed.
    """
    if not isinstance(value, str) or isinstance(keep_last, bool) or not isinstance(keep_last, int):
        raise TypeError("mask() expects (string, int)")
    if keep_last < 0:
        raise ValueError("mask() expects keep_last >= 0")
    if keep_last == 0 or len(value) <= keep_last:
        return MASK
    return MASK + value[-keep_last:]


IS_FRESH = "is_fresh"
"""`is_fresh(ctx.slot)`: rewritten by the adapter to a lookup of the activation's fresh slots."""


def builtin_functions() -> FunctionRegistry:
    """The engine's graph functions (graph-format §5.3), without any connector's functions."""
    return FunctionRegistry(
        [
            ExprFunction(name="count", impl=count, arity=1),
            ExprFunction(name="first", impl=first, arity=1, may_return_unknown=True),
            ExprFunction(name="last", impl=last, arity=1, may_return_unknown=True),
            ExprFunction(name="sort_by", impl=sort_by, arity=2, may_return_unknown=True),
            ExprFunction(name="pct_change", impl=pct_change, arity=2, may_return_unknown=True),
            ExprFunction(name="within", impl=within, arity=3),
            ExprFunction(name="duration", impl=duration, arity=1),
            ExprFunction(name="mask", impl=mask, arity=2),
        ]
    )
