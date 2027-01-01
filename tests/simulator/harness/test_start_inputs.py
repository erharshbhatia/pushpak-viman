"""`start_inputs:` on a root graph's scenario (graph-format §12): the values reach
the graph under test at start through the runtime's own check. Buttons only: no model."""

from pathlib import Path

import pytest

from simulator.harness import HarnessConfig, open_harness
from simulator.loader import LoadedSuite, load_tests_file
from simulator.report import render_report
from simulator.results import RunStatus, SuiteResult
from simulator.spec.scenario import Scenario
from simulator.suite import run_suite

GRAPHS = Path(__file__).parent / "start_input_graphs"
VOCABULARY = "tests.simulator.harness.vocabulary:install"


async def test_scenario_start_inputs_skip_and_confirm() -> None:
    loaded = load_tests_file(GRAPHS / "sim_carry" / "tests.yaml")
    assert isinstance(loaded, LoadedSuite), loaded
    config = HarnessConfig(
        graphs_dir=GRAPHS, graph_under_test="sim_carry", extension_hooks=(VOCABULARY,)
    )

    async with open_harness(config) as harness:
        result = await run_suite(loaded, driver=harness.driver, probe=harness.probe)

    assert isinstance(result, SuiteResult)
    statuses = {scenario.scenario_id: scenario.status for scenario in result.results}
    assert statuses == dict.fromkeys(("C1", "C2", "C3"), RunStatus.PASSED), render_report(result)


async def test_a_finished_run_offers_to_the_next_workflow_through_the_orchestrator() -> None:
    """Two graphs in one conversation: `sim_offer` offers the period it asked for, and the
    orchestrator fills `sim_take`'s accepted input from it."""
    loaded = load_tests_file(GRAPHS / "sim_take" / "tests.yaml")
    assert isinstance(loaded, LoadedSuite), loaded
    config = HarnessConfig(
        graphs_dir=GRAPHS, graph_under_test="sim_take", extension_hooks=(VOCABULARY,)
    )

    async with open_harness(config) as harness:
        result = await run_suite(loaded, driver=harness.driver, probe=harness.probe)

    assert isinstance(result, SuiteResult)
    statuses = {scenario.scenario_id: scenario.status for scenario in result.results}
    assert statuses == dict.fromkeys(("T1", "T2"), RunStatus.PASSED), render_report(result)


def test_start_inputs_and_input_are_exclusive() -> None:
    data = {
        "id": "X",
        "title": "both",
        "input": {},
        "start_inputs": {"customer_ref": {"value": "C-1"}},
        "script": [{"user": "hi"}],
    }

    with pytest.raises(ValueError, match="use one"):
        Scenario.model_validate(data)


def test_a_scenario_without_start_inputs_is_stored_as_before() -> None:
    scenario = Scenario.model_validate({"id": "X", "title": "t", "script": [{"user": "hi"}]})

    assert "start_inputs" not in scenario.model_dump(by_alias=True)


async def test_a_name_the_graph_does_not_accept_is_refused() -> None:
    """Only declared names cross: a scenario cannot slip in another slot."""
    config = HarnessConfig(
        graphs_dir=GRAPHS, graph_under_test="sim_carry", extension_hooks=(VOCABULARY,)
    )
    scenario = Scenario.model_validate(
        {
            "id": "X",
            "title": "undeclared",
            "start_inputs": {"which": {"value": "PREVIOUS"}},
            "script": [{"user": "menu"}],
        }
    )

    async with open_harness(config) as harness:
        refused = await harness.driver.start_scenario(scenario)

    assert refused is not None
    assert "which" in refused.reason
    assert "accepts" in refused.reason
