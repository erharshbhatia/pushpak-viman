"""Derived correlation through the simulator harness: a graph whose action has no
`correlate` and whose wait names its `key` receives the mock's signed callback, on
memory and on Postgres. No turn reaches a model."""

from pathlib import Path

from simulator.harness import HarnessConfig, open_harness
from simulator.loader import LoadedSuite, load_tests_file
from simulator.report import render_report
from simulator.results import RunStatus, SuiteResult
from simulator.suite import run_suite

GRAPHS = Path(__file__).parent / "derived_graphs"


def _suite() -> LoadedSuite:
    loaded = load_tests_file(GRAPHS / "sim_derived" / "tests.yaml")
    assert not isinstance(loaded, list), loaded
    return loaded


async def _run(database_url: str | None = None) -> SuiteResult:
    config = HarnessConfig(
        graphs_dir=GRAPHS, graph_under_test="sim_derived", database_url=database_url
    )
    async with open_harness(config) as harness:
        result = await run_suite(_suite(), driver=harness.driver, probe=harness.probe)
        assert isinstance(result, SuiteResult)
        uses = harness.model_use
    assert all(not use.needs_model for use in uses.values()), uses
    return result


async def test_a_callback_reaches_a_keyed_wait_on_memory() -> None:
    result = await _run()

    assert result.results[0].status is RunStatus.PASSED, render_report(result)


async def test_a_callback_reaches_a_keyed_wait_on_postgres(postgres_url: str) -> None:
    result = await _run(postgres_url)

    assert result.results[0].status is RunStatus.PASSED, render_report(result)
