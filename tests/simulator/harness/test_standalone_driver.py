"""`HarnessDriver` and standalone subgraph scenarios: only a builder check builds the
harness root, so the file runner (`rengine sim run`) refuses `input:` before building a world
."""

from engine.application.builder.ports import ScenarioStatus
from simulator.diagnostics import scenario_diagnosis
from simulator.driver import ActionFailed
from simulator.harness.driver import NO_STANDALONE, HarnessDriver
from simulator.harness.world import World
from simulator.runner import ScenarioRunner
from simulator.spec import Scenario
from tests.simulator.fakes import FakeWorld

STANDALONE = Scenario.model_validate(
    {"id": "S1", "title": "alone", "input": {}, "script": [{"user": {"button": "yes"}}]}
)


class NoWorlds:
    async def build(self, scenario_id: str) -> World:
        raise AssertionError(f"no world should be built for {scenario_id}")


async def test_a_driver_without_a_harness_start_refuses_standalone_scenarios() -> None:
    refused = await HarnessDriver(NoWorlds()).start_scenario(STANDALONE)

    assert refused == ActionFailed(NO_STANDALONE)


async def test_a_non_fixture_start_refusal_explains_the_standalone_requirement() -> None:
    run = await ScenarioRunner(driver=HarnessDriver(NoWorlds()), probe=FakeWorld()).run(STANDALONE)
    diagnosis = scenario_diagnosis(
        STANDALONE, run, status=ScenarioStatus.FAILED, model_blocked=False
    )
    assert diagnosis is not None
    assert diagnosis.category == "ACTION_REFUSED"
    assert diagnosis.blame == "TEST"
    assert "alone" in diagnosis.headline
    assert NO_STANDALONE in diagnosis.why
