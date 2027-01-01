"""`diagnose_gpu_issue` end to end on the harness, with only Gemini's HTTP transport replaced:
the agent's finding is used when its evidence is real, and the fault table decides otherwise.
How well a real model investigates is for a run with a real key."""

import json
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

import httpx
import pytest

from simulator.harness import HarnessConfig, open_harness
from simulator.loader import LoadedSuite, load_tests_file
from simulator.report import render_report
from simulator.results import RunStatus, SuiteResult
from simulator.spec import Scenario
from simulator.spec.scenario import TestSuite as Suite
from simulator.suite import run_suite
from tests.conftest import REPO_ROOT
from tests.models.scripted_gemini import Json, Reply, ScriptedGemini, calls, submit

GRAPHS = REPO_ROOT / "graphs"
OTHER_ACCOUNT = {"account_id": "AK-1001", "instance_id": "gpu-nil-01"}
FINDING = {
    "cause": "HARDWARE_FAULT",
    "recommendation": "TALK_TO_ENGINEER",  # the fault table would say OPEN_TICKET
    "confidence": 0.9,
    "explanation": "One GPU fell off the bus after uncorrected memory errors.",
}


class AgentOnlyGemini(ScriptedGemini):
    """Answers the agent from the script; every other request is refused, so the wording of a
    message falls back to its template."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        body: Json = json.loads(request.content)
        if self.unused_replies and _declares(body, "submit_result"):
            return super().handle(request)
        return httpx.Response(400, json={"error": {"code": 400, "message": "refused"}})


def _declares(body: Mapping[str, Any], tool: str) -> bool:
    return any(
        declared["name"] == tool
        for group in body.get("tools", [])
        for declared in group.get("functionDeclarations", [])
    )


def _suite() -> LoadedSuite:
    loaded = load_tests_file(GRAPHS / "diagnose_gpu_issue" / "tests.yaml")
    assert isinstance(loaded, LoadedSuite), loaded
    return loaded


async def _run(
    monkeypatch: pytest.MonkeyPatch, suite: LoadedSuite, *replies: Reply
) -> tuple[SuiteResult, ScriptedGemini]:
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    gemini = AgentOnlyGemini(*replies)
    gemini.install(monkeypatch)
    config = HarnessConfig(graphs_dir=GRAPHS, graph_under_test="diagnose_gpu_issue")
    async with open_harness(config) as harness:
        result = await run_suite(suite, driver=harness.driver, probe=harness.probe)
    assert isinstance(result, SuiteResult)
    return result, gemini


def _one(expected: Mapping[str, str], *visited: str) -> LoadedSuite:
    """The failing GPU of D1, up to the choice of what to do."""
    scenario = Scenario.model_validate(
        {
            "id": "A",
            "title": "The investigation of a failing GPU",
            "fixture": "hardware_fault",
            "contact": {"channel": "CLI", "mobile": "5550100003"},
            "script": [
                {"user": {"text": "menu", "model": {"reading": {"control": "help"}}}},
                {"user": {"button": "DIAGNOSE_GPU_ISSUE"}},
                {"user": {"button": "ERRORS"}},
                {"expect": {"cursor": "offer_action", "ctx": dict(expected)}},
            ],
            "assert": {"visited": list(visited)},
        }
    )
    return replace(_suite(), suite=Suite(scenarios=[scenario]))


def _read_both() -> Json:
    """The graph fixes the account and the instance, so the model gives no arguments."""
    return calls(("instances_get_health", {}), ("instances_list_events", {}))


async def test_every_scenario_holds_when_the_model_is_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _ = await _run(monkeypatch, _suite())

    assert {s.status for s in result.results} == {RunStatus.PASSED}, render_report(result)


async def test_a_finding_with_real_evidence_is_adopted(monkeypatch: pytest.MonkeyPatch) -> None:
    def finish(gemini: ScriptedGemini) -> Json:
        evidence = [{"tool_call_id": r, "shows": "a failing GPU"} for r in gemini.evidence_refs()]
        return submit({**FINDING, "evidence": evidence})

    suite = _one(
        {"cause": "HARDWARE_FAULT", "action": "TALK_TO_ENGINEER"}, "investigate", "adopt_finding"
    )
    result, gemini = await _run(monkeypatch, suite, _read_both(), finish)

    assert result.results[0].status is RunStatus.PASSED, render_report(result)
    assert gemini.unused_replies == 0


async def test_an_account_the_model_names_is_refused_and_never_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def finish(gemini: ScriptedGemini) -> Json:
        refused, *answered = gemini.tool_results()
        assert refused["error"]["code"] == "INVALID_ARGUMENTS"
        assert "evidence_ref" not in refused
        evidence = [{"tool_call_id": r["evidence_ref"], "shows": "a fault"} for r in answered]
        return submit({**FINDING, "evidence": evidence})

    suite = _one({"action": "TALK_TO_ENGINEER"}, "investigate", "adopt_finding")
    result, gemini = await _run(
        monkeypatch, suite, calls(("instances_get_health", OTHER_ACCOUNT)), _read_both(), finish
    )

    assert result.results[0].status is RunStatus.PASSED, render_report(result)
    assert gemini.unused_replies == 0
    # The mock answers with the instance it read: only the customer's own was.
    assert {r["result"]["instance_id"] for r in gemini.tool_results() if _is_health(r)} == {
        "gpu-meg-01"
    }


def _is_health(reply: Json) -> bool:
    return isinstance(reply.get("result"), dict) and "gpus" in reply["result"]


async def test_invented_evidence_leaves_the_decision_to_the_fault_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    invented = submit({**FINDING, "evidence": [{"tool_call_id": "made-up", "shows": "x"}]})

    suite = _one({"cause": "HARDWARE_FAULT", "action": "OPEN_TICKET"}, "investigate", "apply_rules")
    result, _ = await _run(monkeypatch, suite, _read_both(), invented, invented)

    assert result.results[0].status is RunStatus.PASSED, render_report(result)


async def test_an_unsure_finding_leaves_the_decision_to_the_fault_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unsure(gemini: ScriptedGemini) -> Json:
        evidence = [{"tool_call_id": gemini.evidence_refs()[0], "shows": "unclear"}]
        return submit({**FINDING, "confidence": 0.2, "evidence": evidence})

    suite = _one({"action": "OPEN_TICKET"}, "investigate", "apply_rules")
    result, _ = await _run(monkeypatch, suite, _read_both(), unsure)

    assert result.results[0].status is RunStatus.PASSED, render_report(result)
