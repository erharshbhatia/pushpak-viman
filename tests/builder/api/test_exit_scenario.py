"""The builder's end-to-end scenario through `/v1/builder`, on memory and
on Postgres, with `ScriptedChecker` passing the check (the real simulator checker runs it in
`test_exit_scenario_model.py`, real Gemini)."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.bootstrap import Container, build_container
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from tests.builder.api.exit_scenario import exit_world, run_exit_scenario
from tests.builder.checks.conftest import ScriptedChecker
from tests.conftest import make_settings
from tests.persistence.contracts.conftest import _truncate_engine_tables


@pytest.fixture(params=["memory", "postgres"])
async def backend(
    request: pytest.FixtureRequest, frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[Container]:
    if request.param == "memory":
        container = build_container(
            make_settings(),
            clock=frozen_clock,
            ids=seeded_ids,
            persistence="memory",
            configure_logs=False,
        )
        try:
            yield container
        finally:
            await container.aclose()
        return
    url: str = request.getfixturevalue("postgres_url")
    engine = create_async_engine(url)
    try:
        await _truncate_engine_tables(engine)
        container = build_container(
            make_settings(database_url=url),
            clock=frozen_clock,
            ids=seeded_ids,
            configure_logs=False,
        )
        try:
            yield container
        finally:
            await container.aclose()
            await _truncate_engine_tables(engine)
    finally:
        await engine.dispose()


def _all(scenarios: list[Any]) -> list[Any]:
    return scenarios


async def test_publish_activate_pin_roll_back_and_retire(backend: Container) -> None:
    checker = ScriptedChecker()
    async with exit_world(backend, checker) as world:
        check = await run_exit_scenario(world, scenarios=_all)

    assert check["report"]["installed_as"] == "renew_reservation@2"
    [call] = checker.calls
    assert call.candidate.install_version == 2
    assert "Thank you for staying" in str(call.candidate.spec)
    assert call.active["emergency"] == 1
