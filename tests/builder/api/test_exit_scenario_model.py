"""The builder's end-to-end scenario with the real publish gate: the simulator's `ScenarioChecker` runs
`renew_reservation` P1 against the draft with its changed success
template, real Gemini (`make test-model`). The draft keeps P1 only, because a
check runs every scenario the draft stores and the gate needs them all to pass."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from engine.bootstrap import Container, build_container
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.settings import Settings
from simulator.checker import SimulatorScenarioChecker
from tests.builder.api.exit_scenario import exit_world, run_exit_scenario
from tests.conftest import make_settings

pytestmark = pytest.mark.model


@pytest.fixture
async def container(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[Container]:
    built = build_container(
        make_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    try:
        yield built
    finally:
        await built.aclose()


def _p1_only(scenarios: list[Any]) -> list[Any]:
    kept = [s for s in scenarios if isinstance(s, dict) and s.get("id") == "P1"]
    assert len(kept) == 1
    return kept


@pytest.mark.usefixtures("reserve_tenant")
async def test_the_exit_scenario_with_the_simulator_checker(container: Container) -> None:
    checker = SimulatorScenarioChecker(models=Settings().models)
    async with exit_world(container, checker) as world:
        check = await run_exit_scenario(world, scenarios=_p1_only)

    report = check["report"]
    assert report["installed_as"] == "renew_reservation@2"
    assert [(s["id"], s["status"]) for s in report["scenarios"]] == [("P1", "PASSED")]
    assert report["scenarios"][0]["model_calls"] >= 1
