"""The plain check report: each scenario's transcript (what was sent and
said, and the nodes each entry visited), its first failure in one plain sentence, and the node
the conversation was at."""

import pytest

from engine.application.builder.ports import ScenarioStatus
from engine.domain.values import JsonValue
from simulator.assertions import Mismatch
from simulator.checker import scenario_report
from simulator.diagnostics import scenario_diagnosis
from simulator.harness.models import ModelUse
from simulator.plain import plain_check, plain_failure
from simulator.results import Failure, RunStatus
from simulator.runner import ScenarioRunner
from simulator.spec import Scenario
from simulator.transcript import LineKind
from tests.simulator.test_runner import _payment_world


def _scenario(*script: object, **extra: object) -> Scenario:
    return Scenario.model_validate(
        {"id": "P1", "title": "pays", "fixture": "one_account", "script": list(script), **extra}
    )


@pytest.mark.parametrize("actual", [True, False, 3, 3.5, ["ok"], {"flag": True}, None, "actual"])
async def test_using_the_serialized_actual_value_makes_the_check_pass(actual: JsonValue) -> None:
    world = _payment_world()
    world.on_user["set flag"] = lambda active: active.ctx.update(flag=actual)
    runner = ScenarioRunner(driver=world, probe=world)
    first = _scenario({"user": "set flag"}, {"expect": {"ctx": {"flag": "wrong"}}})
    run = await runner.run(first)
    diagnosis = scenario_diagnosis(first, run, status=ScenarioStatus.FAILED, model_blocked=False)
    assert diagnosis is not None
    target = diagnosis.fixes[1].target.model_dump(mode="json")
    replacement = target["suggested_value"]
    assert type(replacement) is type(actual)
    rerun = await runner.run(
        _scenario({"user": "set flag"}, {"expect": {"ctx": {"flag": replacement}}})
    )
    assert rerun.status is RunStatus.PASSED


async def test_diagnosis_preserves_literal_values_that_look_like_references() -> None:
    world = _payment_world()
    actual, expected = "crm.account_ref", "ctx.other_field"
    world.on_user["set flag"] = lambda active: active.ctx.update(flag=actual)
    runner = ScenarioRunner(driver=world, probe=world)
    scenario = _scenario({"user": "set flag"}, {"expect": {"ctx": {"flag": expected}}})
    run = await runner.run(scenario)
    diagnosis = scenario_diagnosis(scenario, run, status=ScenarioStatus.FAILED, model_blocked=False)
    assert diagnosis is not None
    assert f"was {actual!r}, but the test expected it to be {expected!r}" in diagnosis.headline
    assert repr(actual) in diagnosis.why
    assert repr(expected) in diagnosis.fixes[0].detail
    assert repr(actual) in diagnosis.fixes[1].detail
    assert diagnosis.fixes[1].target.suggested_value == actual
    assert plain_check(Mismatch("ctx.order.status", expected, actual)) == (
        f"the saved value “order status” should be {expected}, but it was {actual}"
    )


@pytest.mark.parametrize(
    ("section", "check", "headline", "fix"),
    [
        (
            "expect",
            {"never_says": ["your account"]},
            "said 'your account'",
            "remove 'your account'",
        ),
        (
            "expect",
            {"cursor": "confirm_pay"},
            "was at 'Account confirmation'",
            "to 'Payment confirmation'",
        ),
        (
            "expect",
            {"status": "COMPLETED"},
            "waiting for the customer's answer",
            "leave the workflow finished",
        ),
        ("expect", {"last_edge": "yes"}, "took the 'Turn' exit", "through the 'Yes' exit"),
        (
            "expect",
            {"ctx": {"paid": True}},
            "the saved value 'paid' was not set",
            "set the saved value 'paid' to true",
        ),
        (
            "expect",
            {"binding": {"act": "NEW_INTENT"}},
            "did not interpret the message",
            "interpret the message as 'new intent'",
        ),
        ("assert", {"outcome": "PAID"}, "recorded no outcome", "set the outcome to 'PAID'"),
        (
            "assert",
            {"outcomes": {"example": "PAID"}},
            "the 'example' workflow recorded no outcome",
            "set the outcome to 'PAID'",
        ),
        (
            "assert",
            {"visited": ["confirm_pay"]},
            "visited 'Account confirmation'",
            "through 'Payment confirmation'",
        ),
        (
            "assert",
            {"visit_count": {"confirm_pay": 1}},
            "visited 'Payment confirmation' 0 times",
            "visit 'Payment confirmation' once",
        ),
        (
            "assert",
            {"tool_calls": {"accounts.lookup": 1}},
            "called 'Lookup' 0 times",
            "call 'Lookup' once",
        ),
        (
            "assert",
            {"decisions": {"approve": "yes"}},
            "the 'approve' decision did not run",
            "match rule 'yes'",
        ),
        (
            "assert",
            {"created": {"request": 1}},
            "created 0 records of type 'request'",
            "create 1 record of type 'request'",
        ),
    ],
)
async def test_assertion_diagnoses_use_plain_language(
    section: str, check: dict[str, JsonValue], headline: str, fix: str
) -> None:
    world = _payment_world()
    script: list[dict[str, JsonValue]] = [{"user": "show my usage"}]
    final = {}
    if section == "expect":
        script.append({"expect": check})
    else:
        final["assert"] = check
    scenario = _scenario(*script, **final)
    run = await ScenarioRunner(driver=world, probe=world).run(scenario)
    diagnosis = scenario_report(
        scenario,
        run,
        ModelUse(),
        duration_s=0.5,
        names={
            "identify_account/confirm_one": "Account confirmation",
            "confirm_pay": "Payment confirmation",
        },
    ).diagnosis
    assert diagnosis is not None
    assert diagnosis.category == "EXPECTATION_MISMATCH"
    assert headline in diagnosis.headline
    assert "the customer sent 'show my usage'" in diagnosis.why
    assert "'Account confirmation'" in diagnosis.fixes[0].detail
    assert fix in diagnosis.fixes[0].detail
    assert diagnosis.fixes[0].target.check == run.failures[0].checks[0].check


@pytest.mark.parametrize(
    ("entries", "check", "action"),
    [
        (
            [{"fault": {"tool": "instances.get_operation", "kind": "timeout"}}],
            {"never_says": ["your account"]},
            "the customer sent 'show my usage'",
        ),
        (
            [{"contact": {"channel": "CLI", "new": True}}],
            {"says": ["your account"]},
            "the test switched contact to 'CLI new conversation'",
        ),
    ],
)
async def test_reply_diagnosis_names_the_action_that_set_its_window(
    entries: list[object], check: dict[str, object], action: str
) -> None:
    world = _payment_world()
    scenario = _scenario({"user": "show my usage"}, *entries, {"expect": check})
    run = await ScenarioRunner(driver=world, probe=world).run(scenario)
    result = scenario_diagnosis(scenario, run, status=ScenarioStatus.FAILED, model_blocked=False)
    assert result is not None
    assert f"after {action}," in result.why
    if "says" in check:
        assert "sent no reply" in result.headline
        assert "replies sent since that action" in result.why
    else:
        assert "'Is this your account?'" in result.why
        assert "simulated" not in result.why


async def test_the_transcript_lists_the_nodes_each_entry_visited() -> None:
    world = _payment_world()
    scenario = _scenario({"user": "show my usage"}, {"user": {"button": "yes"}})

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    visits = [line for line in run.transcript.lines if line.kind is LineKind.VISITS]
    assert [(line.entry_index, line.nodes) for line in visits] == [
        (0, ("identify_account/confirm_one",)),
        (1, ("await_payment",)),
    ]
    assert visits[0].text == "identify_account/confirm_one"


async def test_a_failed_expect_names_its_entry_its_checks_and_the_node() -> None:
    world = _payment_world()
    scenario = _scenario(
        {"user": "show my usage"},
        {"expect": {"status": "COMPLETED", "says": ["Paid"]}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    (failure,) = run.failures
    assert (failure.entry_index, failure.entry_kind) == (1, "expect")
    assert failure.node == "identify_account/confirm_one"
    assert [check.check for check in failure.checks] == ["status", "says"]
    assert plain_failure(failure) == (
        "Entry 2 (a check): the bot should be finished, but it was waiting for the customer's "
        "answer; the bot should say 'Paid', but it said [Is this your account?]."
    )


async def test_the_report_carries_the_transcript_and_a_plain_failure() -> None:
    world = _payment_world()
    scenario = _scenario({"user": "show my usage"}, {"expect": {"cursor": "confirm_pay"}})
    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    report = scenario_report(scenario, run, ModelUse(), duration_s=0.5)
    data = report.to_json()

    assert report.status is ScenarioStatus.FAILED
    assert data["failures"] == ["script[1]: cursor: expected confirm_pay, got "
                                "identify_account/confirm_one"]  # fmt: skip
    assert data["failure"] == (
        "Entry 2 (a check): the conversation should be at “confirm_pay”, but it was at "
        "“identify_account/confirm_one”."
    )
    assert data["failure_entry"] == 1
    assert data["failure_node"] == "identify_account/confirm_one"
    assert data["failure_node_id"] == "confirm_one"
    transcript = data["transcript"]
    assert isinstance(transcript, list)
    assert transcript[1] == {
        "kind": "user",
        "text": "show my usage",
        "entry": 0,
        "nodes": [],
        "edges": [],
    }
    assert {"kind": "visits", "text": "identify_account/confirm_one", "entry": 0,
            "nodes": ["identify_account/confirm_one"], "edges": []} in transcript  # fmt: skip
    assert {
        "kind": "reply",
        "text": "Is this your account?",
        "entry": 0,
        "nodes": [],
        "edges": [],
    } in transcript


async def test_a_passing_report_has_no_failure() -> None:
    world = _payment_world()
    scenario = _scenario({"user": "show my usage"}, {"expect": {"status": "AWAITING_INPUT"}})
    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    data = scenario_report(scenario, run, ModelUse(), duration_s=0.1).to_json()

    assert run.status is RunStatus.PASSED
    assert (data["failure"], data["failure_entry"], data["failure_node_id"]) == (None, None, None)
    assert data["transcript"]


def test_refusals_and_final_checks_read_plainly() -> None:
    refused = Failure("operation op-1: not found", entry_index=2, entry_kind="event")
    final = Failure(
        "outcome: expected PAID, got none",
        entry_kind="assert",
        checks=(Mismatch("outcome", "PAID", "none"),),
    )

    assert plain_failure(refused) == (
        "Entry 3 (an update from another system): operation op-1: not found"
    )
    assert plain_failure(final) == (
        "At the final check: the conversation should end with “PAID”, but it ended with “none”."
    )
    assert plain_failure(Failure("scenario start refused: no fixture")) == (
        "At the start: scenario start refused: no fixture"
    )


def test_each_check_has_a_plain_sentence() -> None:
    assert plain_check(Mismatch("slow_gpu.status", "WAITING_EVENT", "COMPLETED")) == (
        "the bot should be waiting for an update from another system, but it was finished"
    )
    assert plain_check(Mismatch("ctx.order.status", "'PAID'", "not set")) == (
        "the saved value “order status” should be 'PAID', but it was not set"
    )
    assert plain_check(Mismatch("tool_calls.instances.restart", "1", "0")) == (
        "“Restart” should be called 1 time(s), but it was called 0"
    )
    assert plain_check(Mismatch("created.tickets", "1", "0")) == (
        "1 tickets should be created, but 0 were"
    )
