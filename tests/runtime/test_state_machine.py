"""Runs the runtime state machine (`state_machine.py`): 1,000 runs on memory repositories
and fewer on Postgres, where row locks and `SKIP LOCKED` are real."""

import pytest
from hypothesis import HealthCheck, settings
from hypothesis.stateful import run_state_machine_as_test

from tests.runtime.state_machine import RuntimeMachine

MEMORY_RUNS = 1000
POSTGRES_RUNS = 25


def _settings(runs: int) -> settings:
    return settings(
        max_examples=runs,
        stateful_step_count=30,
        deadline=None,
        database=None,
        derandomize=True,
        suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
    )


def test_runtime_invariants_hold_on_memory() -> None:
    # hypothesis ships run_state_machine_as_test without annotations.
    run_state_machine_as_test(RuntimeMachine, settings=_settings(MEMORY_RUNS))  # type: ignore[no-untyped-call]


@pytest.mark.usefixtures("postgres_url")
def test_runtime_invariants_hold_on_postgres(postgres_url: str) -> None:
    class PostgresMachine(RuntimeMachine):
        database_url = postgres_url

        def teardown(self) -> None:
            self.run(_truncate(postgres_url))
            super().teardown()

    run_state_machine_as_test(PostgresMachine, settings=_settings(POSTGRES_RUNS))  # type: ignore[no-untyped-call]


async def _truncate(url: str) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    from tests.persistence.contracts.conftest import _truncate_engine_tables

    engine = create_async_engine(url)
    try:
        await _truncate_engine_tables(engine)
    finally:
        await engine.dispose()
