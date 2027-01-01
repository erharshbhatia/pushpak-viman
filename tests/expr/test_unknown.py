"""UNKNOWN truth tables (graph-format §5.2; decided: false && UNKNOWN = false,
true || UNKNOWN = true, everything else with UNKNOWN is UNKNOWN)."""

import pytest

from engine.expr.port import Activation, ExpressionEngine
from engine.expr.unknown import UNKNOWN, Truth, Unknown, and3, not3, or3
from tests.expr.conftest import compile_ok

T, F, U = True, False, UNKNOWN

AND = [
    (T, T, T),
    (T, F, F),
    (F, T, F),
    (F, F, F),
    (T, U, U),
    (U, T, U),
    (F, U, F),
    (U, F, F),
    (U, U, U),
]
OR = [
    (T, T, T),
    (T, F, T),
    (F, T, T),
    (F, F, F),
    (T, U, T),
    (U, T, T),
    (F, U, U),
    (U, F, U),
    (U, U, U),
]


def _cel(value: Truth) -> str:
    return "ctx.u" if isinstance(value, Unknown) else str(value).lower()


def _eval(engine: ExpressionEngine, source: str) -> object:
    return engine.evaluate(compile_ok(engine, source), Activation(ctx={"u": UNKNOWN, "n": 5}))


@pytest.mark.parametrize(("a", "b", "expected"), AND)
def test_and_truth_table(engine: ExpressionEngine, a: Truth, b: Truth, expected: Truth) -> None:
    assert and3(a, b) == expected
    assert _eval(engine, f"{_cel(a)} && {_cel(b)}") == expected


@pytest.mark.parametrize(("a", "b", "expected"), OR)
def test_or_truth_table(engine: ExpressionEngine, a: Truth, b: Truth, expected: Truth) -> None:
    assert or3(a, b) == expected
    assert _eval(engine, f"{_cel(a)} || {_cel(b)}") == expected


@pytest.mark.parametrize(("a", "expected"), [(T, F), (F, T), (U, U)])
def test_not_truth_table(engine: ExpressionEngine, a: Truth, expected: Truth) -> None:
    assert not3(a) == expected
    assert _eval(engine, f"!{_cel(a)}") == expected


@pytest.mark.parametrize(
    "source",
    ["ctx.u == 1", "ctx.u != 1", "ctx.u < 1", "ctx.u >= ctx.n", "ctx.u + 1 > 0",
     "ctx.n > ctx.u", "ctx.u ? 1 : 2", "UNKNOWN", "UNKNOWN == UNKNOWN", "ctx.missing == 1"],
)  # fmt: skip
def test_comparisons_and_arithmetic_with_unknown_are_unknown(
    engine: ExpressionEngine, source: str
) -> None:
    assert _eval(engine, source) == UNKNOWN


def test_unknown_is_never_silently_false() -> None:
    with pytest.raises(TypeError):
        bool(UNKNOWN)
    assert Unknown("stale") == UNKNOWN
    assert repr(Unknown("stale")) == "UNKNOWN(stale)"
