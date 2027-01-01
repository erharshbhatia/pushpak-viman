"""`expect: {root: …}` and `assert: {outcomes: …}`: checks on a non-focused root and
per-root outcomes, through the in-memory test double of the simulator's ports."""

import pytest
from pydantic import ValidationError

from engine.application.builder.diagnosis import DiagnosisCategory, diagnose
from engine.application.builder.ports import ScenarioStatus
from engine.domain.traversal import TraversalStatus
from simulator.diagnostics import scenario_diagnosis
from simulator.results import RunStatus
from simulator.runner import ScenarioRunner
from simulator.spec import ExpectSpec, Scenario
from tests.simulator.fakes import FakeWorld


def _scenario(*script: object, **extra: object) -> Scenario:
    return Scenario.model_validate({"id": "H10", "title": "t", "script": list(script), **extra})


def _world() -> FakeWorld:
    def preempt(world: FakeWorld) -> None:
        world.move("ask_location", TraversalStatus.AWAITING_INPUT)
        world.roots = {
            "slow_gpu": ("heat_checks/ask_context", TraversalStatus.AWAITING_INPUT),
            "emergency": ("ask_location", TraversalStatus.AWAITING_INPUT),
        }
        world.outcomes = {"restart_gpu": "NOT_PAID"}

    return FakeWorld(on_user={"sparks!": preempt})


async def test_root_expect_reads_the_named_root() -> None:
    world = _world()
    scenario = _scenario(
        {"user": "sparks!"},
        {"expect": {"cursor": "ask_location"}},
        {
            "expect": {
                "root": "slow_gpu",
                "status": "AWAITING_INPUT",
                "cursor": "heat_checks/ask_context",
            }
        },
        assertion={"outcomes": {"restart_gpu": "NOT_PAID"}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.PASSED, run.failures


async def test_root_expect_failure_names_the_root() -> None:
    world = _world()
    scenario = _scenario(
        {"user": "sparks!"},
        {"expect": {"root": "slow_gpu", "status": "CANCELLED"}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    assert run.status is RunStatus.FAILED
    assert "slow_gpu.status: expected CANCELLED, got AWAITING_INPUT" in run.failures[0].message
    result = scenario_diagnosis(
        scenario,
        run,
        status=ScenarioStatus.FAILED,
        model_blocked=False,
        names={"heat_checks/ask_context": "Ask about usage", "ask_location": "Ask location"},
    )
    assert result is not None
    assert result.headline.startswith("At 'Ask about usage',")
    assert result.step is not None
    assert result.step.node == "heat_checks/ask_context"
    assert result.fixes[0].target.node == "heat_checks/ask_context"
    assert "'Ask about usage'" in result.fixes[0].detail
    assert "'Ask location'" not in result.fixes[0].detail


async def test_outcomes_mismatch_is_reported_per_root() -> None:
    world = _world()
    scenario = _scenario(
        {"user": "sparks!"},
        assertion={"outcomes": {"restart_gpu": "PAID", "slow_gpu": "EXPLAINED"}},
    )

    run = await ScenarioRunner(driver=world, probe=world).run(scenario)

    messages = [failure.message for failure in run.failures]
    assert messages == [
        "outcomes.restart_gpu: expected PAID, got NOT_PAID",
        "outcomes.slow_gpu: expected EXPLAINED, got none",
    ]


async def test_last_edge_fix_reruns_with_the_raw_label_even_if_it_is_also_a_node_id() -> None:
    world = _world()
    world.on_user["continue"] = lambda active: active.move(
        "ask_location", TraversalStatus.AWAITING_INPUT, edge="next"
    )
    runner = ScenarioRunner(driver=world, probe=world)
    names = {"next": "An unrelated node", "ask_location": "Ask location"}
    action = {"user": "continue"}
    scenario = _scenario(action, {"expect": {"last_edge": "timeout"}})
    run = await runner.run(scenario)
    assert run.status is RunStatus.FAILED
    result = scenario_diagnosis(
        scenario, run, status=ScenarioStatus.FAILED, model_blocked=False, names=names
    )
    assert result is not None
    suggested = result.fixes[1].target.model_dump(mode="json")["suggested_value"]
    assert suggested == "next"
    assert result.evidence.checks[0].actual == "next"
    rerun = await runner.run(_scenario(action, {"expect": {"last_edge": suggested}}))
    assert rerun.status is RunStatus.PASSED
    assert "'Next' exit" in result.headline
    assert "An unrelated node" not in result.why
    assert "'Next' exit" in result.fixes[1].detail

    fallback = diagnose(
        DiagnosisCategory.EXPECTATION_MISMATCH,
        step=result.step,
        evidence=result.evidence,
        expectation_value=suggested,
        has_expectation_value=True,
        names=names,
    )
    assert "expect 'Next' for last_edge" in fallback.fixes[1].detail
    assert fallback.fixes[1].target.suggested_value == "next"


def test_root_alone_is_not_a_check() -> None:
    with pytest.raises(ValidationError, match="at least one check"):
        ExpectSpec.model_validate({"root": "slow_gpu"})


def test_root_must_be_a_graph_id() -> None:
    with pytest.raises(ValidationError):
        ExpectSpec.model_validate({"root": "slow_gpu@1", "status": "COMPLETED"})
