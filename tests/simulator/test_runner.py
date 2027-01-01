"""Runner: every script entry against the in-memory test double of the driver/probe ports."""

from datetime import timedelta

from engine.application.builder.ports import ScenarioStatus
from engine.domain.traversal import TraversalStatus
from engine.graph.positions import Location
from simulator.diagnostics import scenario_diagnosis
from simulator.driver import ResolvedEvent
from simulator.probe import ToolCallRecord
from simulator.results import RunStatus
from simulator.runner import ScenarioRunner
from simulator.spec import ButtonPress, ContactSpec, FaultSpec, Scenario
from simulator.transcript import LineKind
from tests.simulator.fakes import FakeWorld


def _scenario(*script: object, **extra: object) -> Scenario:
    return Scenario.model_validate(
        {"id": "P1", "title": "pays", "fixture": "one_account", "script": list(script), **extra}
    )


def _payment_world() -> FakeWorld:
    """A toy world: ask to pay → confirm → wait for the callback → paid."""

    def ask(world: FakeWorld) -> None:
        world.move("identify_account/confirm_one", TraversalStatus.AWAITING_INPUT, edge="turn")
        world.say("Is this your account?")

    def confirm(world: FakeWorld) -> None:
        world.move("await_payment", TraversalStatus.WAITING_EVENT, edge="yes")
        world.ctx = {"order": {"reference_id": "REF-1", "amount": "1240.00"}}
        world.tool_calls_.append(ToolCallRecord("instances.restart", "CONFIRMED"))
        world.say("Your usage is ₹1,240.00. Pay here: https://pay/REF-1")

    def callback(world: FakeWorld, event: ResolvedEvent) -> None:
        if event.key == "REF-1" and event.status == "PAID":
            world.move("get_receipt", TraversalStatus.COMPLETED, edge=f"event.{event.source}")
            world.outcome_ = "PAID"
            world.say("Payment successful")

    return FakeWorld(on_user={"show my usage": ask, "button:yes": confirm}, on_event=callback)


async def test_happy_path_passes_and_records_a_transcript() -> None:
    world = _payment_world()
    scenario = _scenario(
        {"user": "show my usage"},
        {"expect": {"cursor": "identify_account/confirm_one", "says": ["your account"]}},
        {"user": {"button": "yes"}},
        {
            "expect": {
                "status": "WAITING_EVENT",
                "says": ["₹1,240.00"],
                "ctx": {"order.amount": 1240},
            }
        },
        {"event": {"source": "payment", "key": "$order.reference_id", "status": "PAID"}},
        {"expect": {"status": "COMPLETED", "says": ["Payment successful"]}},
        **{
            "assert": {
                "outcome": "PAID",
                "visited": ["await_payment", "get_receipt"],
                "tool_calls": {"instances.restart": 1},
            }
        },
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.PASSED, run.failures
    assert run.failures == ()
    assert run.edges_taken == (
        "identify_account/confirm_one->await_payment:yes",
        "await_payment->get_receipt:event.payment",
    )
    kinds = [line.kind for line in run.transcript.lines]
    assert kinds[:5] == [
        LineKind.CONTACT,
        LineKind.USER,
        LineKind.VISITS,
        LineKind.REPLY,
        LineKind.EXPECT,
    ]
    assert kinds[-1] is LineKind.ASSERT
    assert (world.runs_started, world.runs_ended) == (1, 1)


async def test_event_references_are_resolved_from_ctx() -> None:
    world = _payment_world()
    scenario = _scenario(
        {"user": {"button": "yes"}},
        {
            "event": {
                "source": "payment",
                "key": "$ctx.order.reference_id",
                "status": "PAID",
                "amount": "$order.amount",
            }
        },
    )

    await ScenarioRunner(driver=world, probe=world).run(scenario)

    posted = [arg for method, arg in world.calls if method == "post_event"]
    assert posted == [ResolvedEvent("payment", "REF-1", "PAID", {"amount": "1240.00"})]


async def test_unset_event_reference_fails_the_run_at_that_entry() -> None:
    world = _payment_world()
    locations = {1: Location("tests.yaml", 12, 9)}
    scenario = _scenario(
        {"user": "show my usage"},
        {"event": {"source": "payment", "key": "$order.reference_id"}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario, locate_entry=locations.get)

    assert run.status is RunStatus.FAILED
    (failure,) = run.failures
    assert failure.message == "event key $order.reference_id: ctx.order.reference_id is not set"
    assert (failure.entry_index, failure.where()) == (1, "tests.yaml:12")
    assert not [m for m, _ in world.calls if m == "post_event"]
    diagnosis = scenario_diagnosis(scenario, run, status=ScenarioStatus.FAILED, model_blocked=False)
    assert diagnosis is not None
    assert "event 'payment'" in diagnosis.headline
    assert "show my usage" not in diagnosis.headline
    assert "order reference id is not set" in diagnosis.why


async def test_failed_expect_stops_the_run_and_says_why() -> None:
    world = _payment_world()
    scenario = _scenario(
        {"user": "show my usage"},
        {"expect": {"cursor": "confirm_pay"}},
        {"user": {"button": "yes"}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.FAILED
    assert run.failures[0].message == (
        "cursor: expected confirm_pay, got identify_account/confirm_one"
    )
    assert run.failures[0].entry_index == 1
    assert [m for m, _ in world.calls].count("send_user") == 1
    assert world.runs_ended == 1


async def test_says_only_sees_replies_since_the_last_action() -> None:
    world = _payment_world()
    scenario = _scenario(
        {"user": "show my usage"},
        {"user": {"button": "yes"}},
        {"expect": {"says": ["your account"]}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.FAILED
    assert run.failures[0].message.startswith("says: expected 'your account'")


async def test_advance_moves_the_clock_by_the_duration() -> None:
    def expire(world: FakeWorld, delta: timedelta) -> None:
        if delta >= timedelta(minutes=15):
            world.move("expired_close", TraversalStatus.COMPLETED, edge="timeout")
            world.say("Your payment link expired.")

    world = FakeWorld(on_advance=expire)
    scenario = _scenario(
        {"advance": "16m"},
        {"expect": {"last_edge": "timeout", "says": ["expired"]}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.PASSED, run.failures
    assert ("advance_clock", timedelta(minutes=16)) in world.calls


async def test_contact_and_fault_entries_reach_the_driver() -> None:
    world = FakeWorld()
    scenario = _scenario(
        {"contact": {"mobile": "5550100001", "new": True}},
        {"fault": {"tool": "instances.get_operation", "kind": "timeout", "times": 2}},
        {"user": {"button": "1"}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.PASSED
    assert world.calls[1:] == [
        ("switch_contact", ContactSpec(mobile="5550100001", new=True)),
        ("inject_fault", FaultSpec(tool="instances.get_operation", kind="timeout", times=2)),
        ("send_user", ButtonPress(button="1")),
    ]


async def test_crash_entry_defers_the_scenario() -> None:
    world = FakeWorld()
    scenario = _scenario({"user": "hi"}, {"crash": "worker"}, {"user": "after"})

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.DEFERRED
    assert "not run yet" in run.failures[0].message
    assert [m for m, _ in world.calls].count("send_user") == 1


async def test_refused_action_fails_the_run() -> None:
    world = FakeWorld(refuse={"post_event": "webhook rejected: 401"})
    scenario = _scenario({"event": {"source": "payment", "key": "REF-9", "status": "PAID"}})

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.FAILED
    assert run.failures[0].message == "webhook rejected: 401"


async def test_refused_start_fails_before_the_script() -> None:
    world = FakeWorld(refuse={"start_scenario": "unknown fixture one_account"})

    run = await ScenarioRunner(driver=world, probe=world).run(_scenario({"user": "hi"}))

    assert run.failures[0].message == "scenario start refused: unknown fixture one_account"
    assert world.runs_ended == 1


async def test_harness_exception_becomes_an_error_run_and_still_ends_the_scenario() -> None:
    world = FakeWorld(explode_on="send_user")
    scenario = _scenario({"user": "hi"})
    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.ERROR
    assert run.failures[0].message == "harness error: RuntimeError: boom in send_user"
    assert run.failures[0].detail is not None
    assert "Traceback (most recent call last)" in run.failures[0].detail
    assert world.runs_ended == 1
    diagnosis = scenario_diagnosis(scenario, run, status=ScenarioStatus.ERROR, model_blocked=False)
    assert diagnosis is not None
    assert diagnosis.category == "HARNESS_ERROR"
    assert scenario.title in diagnosis.headline
    assert diagnosis.why.endswith("RuntimeError: boom in send_user.")
    assert diagnosis.evidence.detail == run.failures[0].detail


async def test_failed_assert_reports_every_mismatch_at_the_assert_block() -> None:
    world = _payment_world()
    scenario = _scenario(
        {"user": "show my usage"},
        **{"assert": {"outcome": "PAID", "tool_calls": {"instances.restart": 1}}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(
        scenario, assert_location=Location("tests.yaml", 30, 5)
    )

    assert run.status is RunStatus.FAILED
    assert [f.message for f in run.failures] == [
        "outcome: expected PAID, got none",
        "tool_calls.instances.restart: expected 1, got 0",
    ]
    assert {f.where() for f in run.failures} == {"tests.yaml:30"}
