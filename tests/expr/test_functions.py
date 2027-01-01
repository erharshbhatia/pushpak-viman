"""Custom functions (graph-format §5.3) and their registry, including edge cases."""

from datetime import timedelta

import pytest

from engine.expr.functions import (
    ExprFunction,
    FunctionRegistrationError,
    FunctionRegistry,
    builtin_functions,
    count,
    duration,
    first,
    last,
    mask,
    parse_duration,
    pct_change,
    sort_by,
    within,
)
from engine.expr.unknown import UNKNOWN


def test_count_first_last() -> None:
    assert count([1, 2, 3]) == 3
    assert count({"a": 1}) == 1
    assert first([4, 5]) == 4
    assert last([4, 5]) == 5
    assert first([]) == UNKNOWN
    assert last([]) == UNKNOWN
    with pytest.raises(TypeError):
        count(3)


def test_sort_by_sorts_a_copy_and_is_unknown_when_a_field_is_missing() -> None:
    items: list[object] = [{"n": 2}, {"n": 1}]
    assert sort_by(items, "n") == [{"n": 1}, {"n": 2}]  # type: ignore[arg-type]
    assert items == [{"n": 2}, {"n": 1}]
    assert sort_by([{"n": 1}, {"m": 2}], "n") == UNKNOWN
    with pytest.raises(TypeError):
        sort_by([1, 2], "n")


def test_pct_change_from_zero_is_unknown() -> None:
    assert pct_change(110, 100) == pytest.approx(10.0)
    assert pct_change(50, 100) == pytest.approx(-50.0)
    assert pct_change(5, 0) == UNKNOWN
    assert pct_change(0, 0) == UNKNOWN


def test_within_is_inclusive_and_handles_zero() -> None:
    assert within(105, 100, 5) is True
    assert within(106, 100, 5) is False
    assert within(0, 0, 10) is True
    with pytest.raises(ValueError, match="non-negative"):
        within(1, 1, -1)


def test_duration_accepts_days_and_combinations() -> None:
    assert parse_duration("15m") == timedelta(minutes=15)
    assert parse_duration("3d") == timedelta(days=3)
    assert parse_duration("1h30m") == timedelta(minutes=90)
    assert duration(timedelta(seconds=5)) == timedelta(seconds=5)
    with pytest.raises(ValueError, match="invalid duration"):
        parse_duration("soon")


def test_mask_keeps_last_digits_and_hides_length() -> None:
    assert mask("10000006", 4) == "••••0006"
    assert mask("123", 4) == "••••"
    assert mask("12345", 0) == "••••"
    with pytest.raises(ValueError, match="keep_last"):
        mask("123", -1)


def test_registry_rejects_bad_and_duplicate_names_and_lists_namespaces() -> None:
    registry = builtin_functions()
    registry.register(ExprFunction(name="acme.is_code", impl=lambda v: True, arity=1))

    assert registry.namespaces() == {"acme"}
    assert {"count", "first", "acme.is_code"} <= registry.names()
    with pytest.raises(FunctionRegistrationError, match="already registered"):
        registry.register(ExprFunction(name="count", impl=count, arity=1))
    with pytest.raises(FunctionRegistrationError, match="must be"):
        FunctionRegistry([ExprFunction(name="a.b.c", impl=count, arity=1)])
