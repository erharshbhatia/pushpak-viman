"""The harness end to end on a small buttons-only graph: engine + the tenant's mock + one frozen clock,
the conversation layer's `HandleTurn`, the mock's signed callback through the webhook router,
and a wait timeout fired by `advance`. No turn reaches a model (no `GOOGLE_API_KEY` needed)."""

from pathlib import Path

import pytest

from engine.domain.outcome import StoredAttachment
from engine.response.composer_types import OutboundMessage
from engine.response.outbox import message_payload
from simulator.harness import HarnessConfig, open_harness
from simulator.harness.probe import _reply
from simulator.loader import LoadedSuite, load_tests_file
from simulator.results import RunStatus, SuiteResult
from simulator.suite import run_suite

GRAPHS = Path(__file__).parent / "graphs"


def _suite() -> LoadedSuite:
    loaded = load_tests_file(GRAPHS / "sim_restart" / "tests.yaml")
    assert not isinstance(loaded, list), loaded
    return loaded


async def _run(config: HarnessConfig, *ids: str) -> SuiteResult:
    async with open_harness(config) as harness:
        result = await run_suite(
            _suite(), driver=harness.driver, probe=harness.probe, scenario_ids=ids
        )
        assert isinstance(result, SuiteResult)
        uses = harness.model_use
    assert all(not use.needs_model for use in uses.values()), uses
    return result


def _config(database_url: str | None = None) -> HarnessConfig:
    return HarnessConfig(
        graphs_dir=GRAPHS, graph_under_test="sim_restart", database_url=database_url
    )


def _status(result: SuiteResult) -> dict[str, RunStatus]:
    return {scenario.scenario_id: scenario.status for scenario in result.results}


def _explain(result: SuiteResult) -> str:
    from simulator.report import render_report

    return render_report(result)


def test_subgraph_probe_keeps_an_attachment_only_reply_after_stripping_the_welcome() -> None:
    welcome = "Hello!"
    message = OutboundMessage(
        text=welcome,
        welcome_length=len(welcome),
        attachments=(StoredAttachment(media_id="saved-report", file_name="report.pdf"),),
    )

    reply = _reply(message_payload(message), include_welcome=False)

    assert reply is not None
    assert reply.text == ""


async def test_signed_callback_and_timer_on_memory() -> None:
    result = await _run(_config(), "S1", "S2")

    assert _status(result) == {"S1": RunStatus.PASSED, "S2": RunStatus.PASSED}, _explain(result)


async def test_a_button_not_on_offer_fails_readably() -> None:
    result = await _run(_config(), "S3")

    run = result.results[0].runs[0]
    assert run.status is RunStatus.FAILED
    assert "button 'maybe' is not on offer" in run.failures[0].message
    assert "yes" in run.failures[0].message


async def test_repeat_runs_start_from_a_fresh_world_on_postgres(postgres_url: str) -> None:
    async with open_harness(_config(postgres_url)) as harness:
        result = await run_suite(
            _suite(), driver=harness.driver, probe=harness.probe, repeat=2, scenario_ids=["S1"]
        )

    assert isinstance(result, SuiteResult)
    assert result.results[0].passed_runs == 2, _explain(result)


@pytest.mark.parametrize("scenario", ["S2"])
async def test_timer_scenario_on_postgres(postgres_url: str, scenario: str) -> None:
    result = await _run(_config(postgres_url), scenario)

    assert _status(result) == {scenario: RunStatus.PASSED}, _explain(result)
