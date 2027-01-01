"""The vendor-neutral operand facts of `ExprAnalysis`: the whole expression as an
operand, comparisons and calls, which the warning rules V019-V023 read."""

import pytest

from engine.expr.cel_analysis import string_value
from engine.expr.port import CallFact, Comparison, ExpressionEngine, Operand, OperandKind
from tests.expr.conftest import compile_ok

PATH = OperandKind.PATH


def _string(text: str) -> Operand:
    return Operand(OperandKind.STRING, text=text)


def _path(*parts: str | int) -> Operand:
    return Operand(PATH, path=parts)


@pytest.mark.parametrize(
    ("source", "whole"),
    [
        ("ctx.account.id", _path("ctx", "account", "id")),
        ("'PAID'", Operand(OperandKind.STRING, text="PAID")),
        ('"PAID"', Operand(OperandKind.STRING, text="PAID")),
        ("12.5", Operand(OperandKind.NUMBER)),
        ("true", Operand(OperandKind.BOOL)),
        ("null", Operand(OperandKind.NULL)),
        ("[1, 2]", Operand(OperandKind.LIST, items=(Operand(OperandKind.NUMBER),) * 2)),
        ("{'a': 1}", Operand(OperandKind.MAP)),
        ("count(ctx.items)", Operand(OperandKind.OTHER)),
        ("ctx.a + 1", Operand(OperandKind.OTHER)),
    ],
)
def test_the_whole_expression_as_an_operand(
    engine: ExpressionEngine, source: str, whole: Operand
) -> None:
    assert compile_ok(engine, source).analysis.whole == whole


@pytest.mark.parametrize(
    ("source", "outcomes"),
    [
        ("has(turn.text) ? turn.text : ''", (_path("turn", "text"), _string(""))),
        ("ctx.a ? 'X' : ctx.b ? 'Y' : ''", (_string("X"), _string("Y"), _string(""))),
        ("ctx.a + 'x'", (Operand(OperandKind.OTHER),)),
    ],
)
def test_outcomes_are_the_leaves_of_the_conditionals(
    engine: ExpressionEngine, source: str, outcomes: tuple[Operand, ...]
) -> None:
    """What an expression can yield (a value read from the message vs. a code)."""
    assert compile_ok(engine, source).analysis.outcomes == outcomes


def test_comparisons_record_both_operands_and_the_operator(engine: ExpressionEngine) -> None:
    analysis = compile_ok(engine, "ctx.accounts == 'one' && 3 < ctx.tries").analysis

    assert [(c.operator, c.left, c.right) for c in analysis.comparisons] == [
        ("==", _path("ctx", "accounts"), Operand(OperandKind.STRING, text="one")),
        ("<", Operand(OperandKind.NUMBER), _path("ctx", "tries")),
    ]
    assert all(isinstance(c, Comparison) for c in analysis.comparisons)


def test_calls_record_their_operands_including_the_size_method(
    engine: ExpressionEngine,
) -> None:
    analysis = compile_ok(engine, "count(ctx.account) == 1 || ctx.name.size() > 2").analysis

    assert [(c.function, c.args) for c in analysis.calls] == [
        ("count", (_path("ctx", "account"),)),
        ("size", (_path("ctx", "name"),)),
    ]
    assert all(isinstance(c, CallFact) for c in analysis.calls)


def test_macro_variables_are_not_paths(engine: ExpressionEngine) -> None:
    analysis = compile_ok(engine, "ctx.items.exists(i, i.status == 'X')").analysis

    [comparison] = analysis.comparisons
    assert comparison.left == Operand(OperandKind.OTHER)


def test_yaml_literals_carry_no_analysis(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, True)

    assert compiled.is_literal
    assert compiled.analysis.whole is None


@pytest.mark.parametrize(
    ("literal", "value"),
    [("'A'", "A"), ('"A"', "A"), ("r'A\\d'", "A\\d"), ("'''A'''", "A"), ("'a\\nb'", None)],
)
def test_string_literal_values(literal: str, value: str | None) -> None:
    assert string_value(literal) == value
