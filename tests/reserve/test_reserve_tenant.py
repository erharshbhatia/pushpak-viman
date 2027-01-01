"""The test tenant itself: its graphs validate, and every scenario that needs no model runs."""

import pytest

from engine.application.builder.ports import ScenarioStatus
from engine.bootstrap import build_graph_validation_env
from engine.conversation.payloads import intent_payload
from engine.domain.values import JsonValue
from engine.entrypoints.graph_commands import load_coverage_world
from engine.graph.loader import load_graph_file
from simulator.explore import local_check
from tests.conftest import DEMO_GRAPHS
from tests.reserve.extension import install

FILE = DEMO_GRAPHS / "renew_reservation" / "tests.yaml"


def _scenarios() -> list[dict[str, JsonValue]]:
    loaded = load_graph_file(FILE)
    assert not isinstance(loaded, list), loaded
    scenarios = loaded.data["scenarios"]
    assert isinstance(scenarios, list)
    return [scenario for scenario in scenarios if isinstance(scenario, dict)]


def _started_by_button(scenario: dict[str, JsonValue]) -> dict[str, JsonValue]:
    script = scenario["script"]
    assert isinstance(script, list)
    return {
        **scenario,
        "script": [{"user": {"button": intent_payload("RENEW_RESERVATION")}}, *script[1:]],
    }


@pytest.mark.usefixtures("reserve_tenant")
async def test_the_stored_scenarios_pass_without_a_model() -> None:
    env = build_graph_validation_env(extension_hooks=[install])
    world = load_coverage_world(DEMO_GRAPHS / "renew_reservation", env)

    report = await local_check(world, [_started_by_button(row) for row in _scenarios()])

    failed = {row.scenario_id: row.failure for row in report.scenarios if row.failure}
    assert not failed, failed
    assert {row.status for row in report.scenarios} == {ScenarioStatus.PASSED}
    assert len(report.scenarios) == 6
