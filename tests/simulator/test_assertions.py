"""Pure `expect` / `assert` evaluators: a passing and a failing case for every check."""

import pytest
from pydantic import JsonValue

from engine.domain.traversal import TraversalStatus
from simulator.assertions import check_assertion, check_expectation, node_matches, same_value
from simulator.observation import FinalObservation, TurnObservation
from simulator.probe import MISSING, BindingRecord, DecisionRecord, Missing, Reply, ToolCallRecord
from simulator.spec import AssertSpec, ExpectSpec


def _expect(**checks: object) -> ExpectSpec:
    return ExpectSpec.model_validate(checks)


def _assert(**checks: object) -> AssertSpec:
    return AssertSpec.model_validate(checks)


def _checks(spec: ExpectSpec, seen: TurnObservation) -> list[str]:
    return [m.check for m in check_expectation(spec, seen)]


def test_cursor() -> None:
    spec = _expect(cursor="identify_account/confirm_one")

    assert _checks(spec, TurnObservation(cursor="identify_account/confirm_one")) == []
    assert _checks(spec, TurnObservation(cursor="confirm_one")) == ["cursor"]


def test_status() -> None:
    spec = _expect(status="WAITING_EVENT")

    assert _checks(spec, TurnObservation(status=TraversalStatus.WAITING_EVENT)) == []
    assert _checks(spec, TurnObservation(status=TraversalStatus.AWAITING_INPUT)) == ["status"]


def test_last_edge() -> None:
    spec = _expect(last_edge="hint.order_status_hint")

    assert _checks(spec, TurnObservation(last_edge="hint.order_status_hint")) == []
    assert _checks(spec, TurnObservation(last_edge="turn")) == ["last_edge"]


def test_says_is_case_and_space_insensitive_substring() -> None:
    spec = _expect(says=["₹1,240.00", "pay now"])
    replies = (Reply("Your usage is ₹1,240.00."), Reply("Shall I   Pay  NOW?"))

    assert _checks(spec, TurnObservation(replies=replies)) == []
    assert _checks(spec, TurnObservation(replies=(Reply("Your usage is ₹1,200.00"),))) == [
        "says",
        "says",
    ]


def test_never_says() -> None:
    spec = _expect(never_says=["Payment successful"])

    assert _checks(spec, TurnObservation(replies=(Reply("We are waiting for the bank"),))) == []
    assert _checks(spec, TurnObservation(replies=(Reply("payment successful!"),))) == ["never_says"]


def test_ctx_values() -> None:
    spec = _expect(ctx={"order.status": "PENDING", "order.amount": 1240})
    good = {"order.status": "PENDING", "order.amount": "1240.00"}
    bad: dict[str, JsonValue | Missing] = {"order.status": "PAID", "order.amount": MISSING}

    assert _checks(spec, TurnObservation(ctx=dict(good))) == []
    assert _checks(spec, TurnObservation(ctx=bad)) == ["ctx.order.status", "ctx.order.amount"]


def test_binding_act_and_target() -> None:
    spec = _expect(binding={"act": "RESUME", "target": "restart_gpu"})

    assert _checks(spec, TurnObservation(binding=BindingRecord("RESUME", "restart_gpu"))) == []
    assert _checks(spec, TurnObservation(binding=BindingRecord("NEW_INTENT", "slow_gpu"))) == [
        "binding"
    ]
    assert _checks(spec, TurnObservation()) == ["binding"]
    assert (
        _checks(
            _expect(binding={"act": "ANSWER"}),
            TurnObservation(binding=BindingRecord("ANSWER", "x")),
        )
        == []
    )


def test_outcome() -> None:
    spec = _assert(outcome="PAID")

    assert check_assertion(spec, FinalObservation(outcome="PAID")) == []
    (mismatch,) = check_assertion(spec, FinalObservation(outcome=None))
    assert mismatch.render() == "outcome: expected PAID, got none"


def test_visited_in_relative_order_across_frames() -> None:
    spec = _assert(visited=["confirm_one", "create_order", "get_receipt"])
    visits = (
        "identify_account/lookup",
        "identify_account/confirm_one",
        "create_order",
        "await_payment",
        "get_receipt",
    )

    assert check_assertion(spec, FinalObservation(visits=visits)) == []
    reordered = ("create_order", "identify_account/confirm_one", "get_receipt")
    assert [m.check for m in check_assertion(spec, FinalObservation(visits=reordered))] == [
        "visited"
    ]


def test_visit_count() -> None:
    spec = _assert(visit_count={"create_order": 1, "identify_account/confirm_one": 0})

    assert check_assertion(spec, FinalObservation(visits=("create_order", "await_payment"))) == []
    twice = ("create_order", "create_order", "identify_account/confirm_one")
    assert [m.check for m in check_assertion(spec, FinalObservation(visits=twice))] == [
        "visit_count.create_order",
        "visit_count.identify_account/confirm_one",
    ]


def test_tool_calls_exact_count() -> None:
    spec = _assert(tool_calls={"instances.restart": 1, "instances.get_operation": 0})
    one = (ToolCallRecord("instances.restart", "CONFIRMED"), ToolCallRecord("accounts.find", "OK"))

    assert check_assertion(spec, FinalObservation(tool_calls=one)) == []
    two = (*one, ToolCallRecord("instances.restart", "CONFIRMED"))
    assert [m.check for m in check_assertion(spec, FinalObservation(tool_calls=two))] == [
        "tool_calls.instances.restart"
    ]


def test_decisions_use_the_latest_rule_per_policy() -> None:
    spec = _assert(decisions={"eligibility": "allow"})
    decisions = (DecisionRecord("eligibility", "deny"), DecisionRecord("eligibility", "allow"))

    assert check_assertion(spec, FinalObservation(decisions=decisions)) == []
    (mismatch,) = check_assertion(spec, FinalObservation(decisions=()))
    assert mismatch.actual == "no decision"
    unmatched = FinalObservation(decisions=(*decisions, DecisionRecord("eligibility", None)))
    (mismatch,) = check_assertion(spec, unmatched)
    assert mismatch.actual == "no rule matched"
    assert mismatch.actual_value is MISSING
    assert check_assertion(_assert(decisions={"eligibility": "UNKNOWN"}), unmatched) == []


def test_created_records() -> None:
    spec = _assert(created={"tickets": 1})

    assert check_assertion(spec, FinalObservation(created={"tickets": 1})) == []
    assert [m.check for m in check_assertion(spec, FinalObservation(created={}))] == [
        "created.tickets"
    ]


@pytest.mark.parametrize(
    ("expected", "actual", "same"),
    [
        ("PAID", "PAID", True),
        (1240, "1240.00", True),
        ("1240", 1240.0, True),
        (1, True, False),
        (None, None, True),
        (None, MISSING, False),
        ({"a": 1}, {"a": 1}, True),
        ("x", "y", False),
    ],
)
def test_same_value(expected: JsonValue, actual: JsonValue | Missing, same: bool) -> None:
    assert same_value(expected, actual) is same


def test_node_matches_bare_name_in_any_frame_and_path_suffix() -> None:
    assert node_matches("confirm_one", "identify_account/confirm_one")
    assert node_matches("identify_account/confirm_one", "identify_account/confirm_one")
    assert not node_matches("one", "identify_account/confirm_one")
