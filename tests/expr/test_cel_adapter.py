"""CEL adapter: compile-time checks and analysis, evaluation semantics."""

import inspect
import sys
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from engine.expr.port import (
    ROOT_NAMES,
    Activation,
    ExprError,
    ExpressionEngine,
    ExpressionEvaluationError,
    ExprScope,
)
from engine.expr.unknown import UNKNOWN
from tests.expr.conftest import SCOPE, compile_ok

NOW = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("ctx.a +", "syntax error"),
        ("nobody.x", "unknown name 'nobody'"),
        ("nope(1)", "unknown function 'nope'"),
        ("first(1, 2)", "takes 1 argument(s), got 2"),
        ("acme.nope(1)", "unknown function 'acme.nope'"),
        ("is_fresh(params.x)", "is_fresh() expects a ctx path"),
        ("ctx.items.frobnicate()", "unknown function 'frobnicate'"),
    ],
)
def test_compile_errors_are_values(engine: ExpressionEngine, source: str, message: str) -> None:
    result = engine.compile(source, SCOPE)

    assert isinstance(result, ExprError)
    assert message in result.message


def test_scope_limits_names(engine: ExpressionEngine) -> None:
    assert isinstance(engine.compile("value > 1", ExprScope(ROOT_NAMES)), ExprError)
    assert not isinstance(engine.compile("value > 1", SCOPE), ExprError)


def test_analysis_records_reads_guards_and_comparisons(engine: ExpressionEngine) -> None:
    compiled = compile_ok(
        engine,
        "has(ctx.order) ? ctx.order.id : (ctx.polls >= params.max && has(ctx.x) && ctx.x.y)",
    )
    reads = {(ref.path, ref.guarded) for ref in compiled.analysis.references}

    assert (("ctx", "order"), True) in reads
    assert (("ctx", "order", "id"), True) in reads
    assert (("ctx", "polls"), False) in reads
    assert (("ctx", "x", "y"), True) in reads
    assert ("ctx", "polls") in compiled.analysis.compared_paths
    assert not compiled.analysis.may_be_unknown


def test_negated_has_guards_the_other_branch(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, "!has(ctx.a) || ctx.a.b == 1")

    assert all(ref.guarded for ref in compiled.analysis.references)


def test_comprehension_variables_are_local(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, "ctx.items.exists(i, i.amount > 0)")

    assert [ref.path for ref in compiled.analysis.references] == [("ctx", "items")]


def test_may_be_unknown_for_unknown_and_partial_functions(engine: ExpressionEngine) -> None:
    assert compile_ok(engine, "first(ctx.l) == 1").analysis.may_be_unknown
    assert compile_ok(engine, "has(ctx.a) ? ctx.a : UNKNOWN").analysis.may_be_unknown
    assert not compile_ok(engine, "count(ctx.l) == 1").analysis.may_be_unknown


def test_literals_and_plain_paths_keep_exact_values(engine: ExpressionEngine) -> None:
    activation = Activation(ctx={"payable": {"net": Decimal("1240.50")}})

    assert engine.evaluate(compile_ok(engine, 3), activation) == 3
    assert engine.evaluate(compile_ok(engine, True), activation) is True
    assert engine.evaluate(compile_ok(engine, "ctx.payable.net"), activation) == Decimal("1240.50")
    assert engine.evaluate(compile_ok(engine, "ctx.payable.gross"), activation) == UNKNOWN


def test_mixed_int_and_decimal_comparisons_work(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, "value > 0 && value <= 100000 && 1 == 1.0")

    assert engine.evaluate(compiled, Activation(local={"value": Decimal("250.5")})) is True


def test_time_arithmetic_with_now_and_durations(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, "now < ctx.at + duration(string(params.m) + 'm')")
    activation = Activation(ctx={"at": NOW}, params={"m": 30}, now=NOW)

    assert engine.evaluate(compiled, activation) is True
    assert engine.evaluate(compile_ok(engine, "now + duration('3d') > now"), activation) is True


def test_is_fresh_sees_stale_slots(engine: ExpressionEngine) -> None:
    activation = Activation(ctx={"fresh": 1, "stale": UNKNOWN})

    assert engine.evaluate(compile_ok(engine, "is_fresh(ctx.fresh)"), activation) is True
    assert engine.evaluate(compile_ok(engine, "is_fresh(ctx.stale)"), activation) is False
    assert engine.evaluate(compile_ok(engine, "is_fresh(ctx.absent)"), activation) is False
    assert engine.evaluate(compile_ok(engine, "has(ctx.stale)"), activation) is False


def test_namespaced_connector_functions(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, "acme.is_code(value) || acme.is_code('x')")

    assert engine.evaluate(compiled, Activation(local={"value": "1234"})) is True
    assert engine.evaluate(compiled, Activation(local={"value": "12"})) is False
    assert "acme.is_code" in compiled.analysis.functions


def test_missing_index_is_unknown(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, "turn.attachments[0]")

    assert engine.evaluate(compiled, Activation(turn={"attachments": []})) == UNKNOWN
    assert (
        engine.evaluate(compile_ok(engine, "size(turn.attachments) > 0"), Activation()) == UNKNOWN
    )


def test_results_are_plain_python_values(engine: ExpressionEngine) -> None:
    compiled = compile_ok(engine, "{'n': sort_by(ctx.l, 'k')[0].k, 'm': mask('10000006', 4)}")

    result = engine.evaluate(compiled, Activation(ctx={"l": [{"k": 2}, {"k": 1}]}))

    assert result == {"n": 1, "m": "••••0006"}
    assert type(result) is dict


def test_type_errors_raise(engine: ExpressionEngine) -> None:
    with pytest.raises(ExpressionEvaluationError, match="failed"):
        engine.evaluate(compile_ok(engine, "1 + 'a'"), Activation())
    with pytest.raises(ExpressionEvaluationError):
        engine.evaluate(compile_ok(engine, "within(1, 2, -5)"), Activation())


def test_is_fresh_guards_the_branch_it_protects_but_has_does_not(engine: ExpressionEngine) -> None:
    fresh = compile_ok(engine, "is_fresh(ctx.lock) && ctx.lock.count >= 3")
    present = compile_ok(engine, "has(ctx.lock) && ctx.lock.count >= 3")

    assert all(ref.fresh_guarded for ref in fresh.analysis.references)
    assert all(ref.guarded for ref in present.analysis.references)
    assert not any(ref.fresh_guarded for ref in present.analysis.references)


def test_macros_bind_their_variable_for_has_and_three_argument_map(
    engine: ExpressionEngine,
) -> None:
    compiled = compile_ok(engine, "ctx.items.exists(i, has(i.discount))")
    mapped = compile_ok(engine, "ctx.items.filter(i, i.n > 1).map(i, i.n)")
    activation = Activation(ctx={"items": [{"n": 1}, {"n": 2, "discount": 1}]})

    assert engine.evaluate(compiled, activation) is True
    assert engine.evaluate(mapped, activation) == [2]
    three_arguments = engine.compile("ctx.items.map(i, i.n > 1, i.n)", SCOPE)
    assert isinstance(three_arguments, ExprError)
    assert "use filter() then map()" in three_arguments.message


def test_errors_inside_a_function_raise_instead_of_reading_as_unknown() -> None:
    from engine.bootstrap import build_graph_validation_env
    from engine.graph.extensions import GraphExtensions

    empty: dict[str, int] = {}

    def broken(extensions: GraphExtensions) -> None:
        extensions.functions.function("acme.broken", arity=1)(lambda value: empty["missing"])

    engine = build_graph_validation_env(extension_hooks=[broken]).expressions
    with pytest.raises(ExpressionEvaluationError, match=r"acme\.broken"):
        engine.evaluate(compile_ok(engine, "acme.broken(1)"), Activation())


@pytest.mark.parametrize(
    "source",
    ["(" * 200 + "1" + ")" * 200, "+".join(["1"] * 1200) + " > 0", "[" * 400 + "]" * 400],
)
def test_too_deeply_nested_expressions_are_compile_errors(
    engine: ExpressionEngine, source: str
) -> None:
    result = engine.compile(source, SCOPE)

    assert isinstance(result, ExprError)
    assert result.message == "expression too deeply nested"


def test_evaluation_that_runs_out_of_stack_is_an_evaluation_error(
    engine: ExpressionEngine,
) -> None:
    compiled = compile_ok(engine, "(" * 25 + "value + 1" + ")" * 25)
    activation = Activation(local={"value": 1})
    assert engine.evaluate(compiled, activation) == 2

    limit = sys.getrecursionlimit()
    sys.setrecursionlimit(len(inspect.stack()) + 60)
    try:
        with pytest.raises(ExpressionEvaluationError, match="too deeply nested"):
            engine.evaluate(compiled, activation)
    finally:
        sys.setrecursionlimit(limit)
