"""Scenarios through the harness for per-answer exits on `CHOOSE`: `last_edge`
reports `choice.<value>` for an answer with its own exit and `next` for one without. Buttons
and explicitly scripted typed choices run without a model."""

from dataclasses import replace
from pathlib import Path

import pytest

from simulator.harness import HarnessConfig, open_harness
from simulator.harness.engine import harness_settings
from simulator.loader import LoadedSuite, load_tests_file
from simulator.report import render_report
from simulator.results import RunStatus, SuiteResult
from simulator.spec.scenario import Scenario
from simulator.suite import run_suite

GRAPHS = Path(__file__).parent / "answer_graphs"


async def test_answers_follow_their_own_exits_in_scenarios() -> None:
    loaded = load_tests_file(GRAPHS / "sim_pick" / "tests.yaml")
    assert isinstance(loaded, LoadedSuite), loaded
    config = HarnessConfig(graphs_dir=GRAPHS, graph_under_test="sim_pick")

    async with open_harness(config) as harness:
        result = await run_suite(loaded, driver=harness.driver, probe=harness.probe)

    assert isinstance(result, SuiteResult)
    statuses = {scenario.scenario_id: scenario.status for scenario in result.results}
    assert statuses == {"A1": RunStatus.PASSED, "A2": RunStatus.PASSED}, render_report(result)


async def test_a_scripted_paraphrased_choice_needs_no_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The extra choice check consumes the scripted answer, as O2 and E2 require."""
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.delenv("RE_MODELS__GOOGLE_API_KEY", raising=False)
    loaded = load_tests_file(GRAPHS / "sim_pick" / "tests.yaml")
    assert isinstance(loaded, LoadedSuite), loaded
    scenario = Scenario.model_validate(
        {
            "id": "PARAPHRASE",
            "title": "A scripted choice in other words stays offline",
            "script": [
                {"user": {"text": "menu", "model": {"reading": {"control": "help"}}}},
                {"user": {"button": "SIM_PICK"}},
                {
                    "user": {
                        "text": "please try that once more",
                        "model": {"act": "ANSWER", "slots": {"option": "RETRY"}},
                    }
                },
                {"expect": {"status": "COMPLETED", "ctx": {"pick": "RETRY"}}},
            ],
            "assert": {"outcome": "DONE", "visited": ["ask", "tell_retry"]},
        }
    )
    loaded = replace(loaded, suite=loaded.suite.model_copy(update={"scenarios": [scenario]}))
    config = HarnessConfig(graphs_dir=GRAPHS, graph_under_test="sim_pick")
    settings = harness_settings(config)
    settings = settings.model_copy(
        update={"models": settings.models.model_copy(update={"google_api_key": None})}
    )
    monkeypatch.setattr("simulator.harness.engine.harness_settings", lambda _: settings)

    async with open_harness(config) as harness:
        result = await run_suite(loaded, driver=harness.driver, probe=harness.probe)

    assert isinstance(result, SuiteResult)
    assert result.results[0].status is RunStatus.PASSED, render_report(result)
    assert not harness.model_use["PARAPHRASE"].needs_model
