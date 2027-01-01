"""Template filters (graph-format §8): a registry plus the engine's formatting filters.

Filters are plain functions with no Jinja dependency so the validator and the composer can
reuse the same formatting (an amount the template shows as `₹1,23,456.00` is the amount the
validator accepts). Bad input raises `FilterInputError`; the renderer turns it into a
`RenderError`, never a blank.

`upper`, `lower`, `default`, and `length` are Jinja built-ins the renderer keeps; the
registry holds the engine's own filters. The allowed set must equal
`engine.graph.templates.DEFAULT_FILTERS`, which validation (V011) checks graphs against.
"""

from collections.abc import Callable, Iterator, Mapping
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from engine.domain.errors import EngineError
from engine.expr.functions import mask as mask_value

type TemplateFilter = Callable[..., str]

JINJA_BUILTIN_FILTERS = frozenset({"upper", "lower", "default", "length"})
"""Jinja's own filters that templates may use; every other built-in is removed."""


class FilterInputError(EngineError, ValueError):
    """A filter got a value it cannot format (e.g. `inr` on text that is not a number)."""


class FilterRegistry(Mapping[str, TemplateFilter]):
    """Engine template filters by name. Extend by `register`, not by editing the renderer."""

    def __init__(self) -> None:
        self._filters: dict[str, TemplateFilter] = {}

    def register(self, name: str, function: TemplateFilter) -> None:
        if name in self._filters or name in JINJA_BUILTIN_FILTERS:
            raise ValueError(f"template filter '{name}' is already registered")
        self._filters[name] = function

    def names(self) -> frozenset[str]:
        """Every filter a template may use: the registered ones plus the kept built-ins."""
        return frozenset(self._filters) | JINJA_BUILTIN_FILTERS

    def __getitem__(self, name: str) -> TemplateFilter:
        return self._filters[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._filters)

    def __len__(self) -> int:
        return len(self._filters)


def default_filters() -> FilterRegistry:
    registry = FilterRegistry()
    registry.register("inr", format_inr)
    registry.register("date", format_date)
    registry.register("datetime", format_datetime)
    registry.register("mask", format_mask)
    return registry


def as_decimal(value: object) -> Decimal:
    """A number (or numeric text) as `Decimal`; booleans and non-numbers are rejected."""
    if isinstance(value, bool):
        raise FilterInputError(f"{value!r} is not a number")
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation as error:
        raise FilterInputError(f"{value!r} is not a number") from error
    if not number.is_finite():
        raise FilterInputError(f"{value!r} is not a finite number")
    return number


def format_inr(value: object) -> str:
    """Rupees with Indian digit grouping and two decimals: `123456` → `₹1,23,456.00`."""
    amount = as_decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if amount < 0 else ""
    whole, _, fraction = f"{abs(amount):.2f}".partition(".")
    return f"{sign}₹{indian_grouping(whole)}.{fraction}"


def indian_grouping(digits: str) -> str:
    """`1234567` → `12,34,567`: the last three digits, then groups of two."""
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])


def format_date(value: object) -> str:
    """A date, datetime, or ISO text as `27 Sep 2026`."""
    return as_date(value).strftime("%d %b %Y")


def format_datetime(value: object) -> str:
    """A datetime or ISO text as `27 Sep 2026, 09:30`."""
    return as_datetime(value).strftime("%d %b %Y, %H:%M")


def format_mask(value: object, keep_last: int = 4) -> str:
    """`••••` and the last `keep_last` characters (fixed width, so the length is hidden)."""
    try:
        return str(mask_value(str(value), keep_last))
    except (TypeError, ValueError) as error:
        raise FilterInputError(f"mask: {error}") from error


def as_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()[:10])
        except ValueError as error:
            raise FilterInputError(f"date: {value!r} is not an ISO date") from error
    raise FilterInputError(f"date: {value!r} is not a date")


def as_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.strip())
        except ValueError as error:
            raise FilterInputError(f"datetime: {value!r} is not an ISO datetime") from error
    raise FilterInputError(f"datetime: {value!r} is not a datetime")
