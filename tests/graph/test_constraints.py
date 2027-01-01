from engine.domain.coverage import Constraint
from engine.graph.analysis.constraints import guard_constraint


def test_guard_negates_earlier_comparison_for_fallback() -> None:
    assert guard_constraint("ctx.result.count >= 2", truth=False) == Constraint(
        "ctx.result.count", "<", 2
    )


def test_collection_size_and_direct_boolean() -> None:
    assert guard_constraint("size(ctx.result.items) == 0") == Constraint(
        "ctx.result.items", "size==", 0
    )
    assert guard_constraint("!ctx.answer.ok") == Constraint("ctx.answer.ok", "==", False)


def test_complex_guard_is_opaque() -> None:
    assert guard_constraint("ctx.test > 1 || ctx.other").operator == "OPAQUE"


def test_field_comparison_preserves_reference_on_both_routes() -> None:
    assert guard_constraint("ctx.current.net == ctx.quoted", truth=False) == Constraint(
        "ctx.current.net", "!=", {"ctx": "ctx.quoted"}
    )


def test_named_parameter_and_input_presence_guards() -> None:
    assert guard_constraint("ctx.current >= params.limit", params={"limit": 4}) == Constraint(
        "ctx.current", ">=", 4
    )
    assert guard_constraint("has(input.customer)", truth=False) == Constraint(
        "input.customer", "present", False
    )
