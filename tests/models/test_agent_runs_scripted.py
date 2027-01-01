"""The real `AdkAgentRunner` (ADK and google-genai unchanged) over a scripted Gemini transport:
the loop's budgets, the allow-list, evidence and its correction, tool failures and timeouts."""

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import replace

import pytest
from pydantic import BaseModel, SecretStr

from engine.domain.clock import SystemClock
from engine.models.adk_agent_runner import AdkAgentRunner
from engine.models.audit import ModelCallRecord
from engine.models.genai_client import GenAIModelClient
from engine.models.port import (
    AgentBudget,
    AgentFailure,
    AgentRequest,
    AgentSuccess,
    ModelFailureKind,
)
from engine.models.tiers import Tier
from engine.models.toolset import (
    AgentToolFailure,
    AgentToolResult,
    AgentToolSpec,
    AgentToolSuccess,
)
from tests.models.helpers import binding_scope, tier_config
from tests.models.scripted_gemini import Json, ScriptedGemini, calls, says, submit


class Query(BaseModel):
    key: str


class Found(BaseModel):
    value: str


class Finding(BaseModel):
    cause: str
    evidence: list[str]


class Shelf:
    """Two citable read-only tools; `lookup` of `missing` fails, of `slow` never answers."""

    def __init__(self) -> None:
        self.refs: list[str] = []
        self.seen: list[tuple[str, str]] = []

    def specs(self) -> Sequence[AgentToolSpec]:
        return [
            AgentToolSpec(name=name, description=name, request_model=Query)
            for name in ("lookup", "history")
        ]

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        assert isinstance(args, Query)
        self.seen.append((name, args.key))
        if args.key == "slow":
            await asyncio.sleep(30)
        self.refs.append(ref := f"ref-{len(self.refs) + 1}")
        if args.key == "missing":
            return AgentToolFailure(code="NOT_FOUND", message="Nothing found.", evidence_ref=ref)
        return AgentToolSuccess(data=Found(value=args.key), evidence_ref=ref, citable=True)


class Records:
    def __init__(self) -> None:
        self.rows: list[ModelCallRecord] = []

    async def record(self, record: ModelCallRecord) -> None:
        self.rows.append(record)


@pytest.fixture
def records() -> Records:
    return Records()


@pytest.fixture
def shelf() -> Shelf:
    return Shelf()


@pytest.fixture
async def runner(records: Records) -> AsyncIterator[AdkAgentRunner]:
    tiers = {Tier.REASONING: tier_config(Tier.REASONING)}
    key, clock = SecretStr("test-key"), SystemClock()
    fallback = GenAIModelClient(api_key=key, tiers=tiers, recorder=records, clock=clock)
    built = AdkAgentRunner(
        api_key=key, tiers=tiers, fallback=fallback, recorder=records, clock=clock
    )
    yield built
    await built.aclose()
    await fallback.aclose()


def request(shelf: Shelf, **budget: float) -> AgentRequest[Finding]:
    limits = AgentBudget(max_tool_calls=4, max_model_calls=5, timeout_s=10.0, max_tokens=10_000)

    def check(finding: Finding) -> str | None:
        invented = [ref for ref in finding.evidence if ref not in shelf.refs]
        return "cite only refs you received" if invented else None

    return AgentRequest(
        tier=Tier.REASONING,
        output_schema=Finding,
        instructions="Find the cause.",
        input="{}",
        budget=replace(limits, **budget),  # type: ignore[arg-type]
        scope=binding_scope(),
        check=check,
    )


async def test_several_tools_then_a_cited_result(
    runner: AdkAgentRunner, shelf: Shelf, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    def conclude(gemini: ScriptedGemini) -> Json:
        return submit({"cause": "torn", "evidence": gemini.evidence_refs()})

    gemini = ScriptedGemini(
        calls(("lookup", {"key": "a"}), ("history", {"key": "a"})),
        calls(("history", {"key": "b"})),
        conclude,
    )
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf), shelf)

    assert isinstance(result, AgentSuccess), result
    assert result.value == Finding(cause="torn", evidence=["ref-1", "ref-2", "ref-3"])
    assert sorted(shelf.seen) == [("history", "a"), ("history", "b"), ("lookup", "a")]
    assert (result.model_calls, result.usage.total_tokens) == (3, 300)
    (row,) = records.rows
    assert row.stop_reason == "SUBMITTED"
    budget = row.request["budget"]
    assert isinstance(budget, dict)
    assert budget["max_tokens"] == 10_000


async def test_a_tool_outside_the_list_is_refused_and_the_run_goes_on(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(
        calls(("delete_item", {"key": "a"})), submit({"cause": "unknown", "evidence": []})
    )
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf), shelf)

    assert isinstance(result, AgentSuccess), result
    assert shelf.seen == []
    assert [(c.name, c.error_code) for c in result.tool_calls] == [
        ("delete_item", "TOOL_NOT_ALLOWED")
    ]
    assert gemini.tool_results()[0]["error"]["code"] == "TOOL_NOT_ALLOWED"


async def test_past_the_tool_call_cap_calls_are_refused_and_it_must_conclude(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(
        calls(("lookup", {"key": "a"})),
        calls(("lookup", {"key": "b"})),
        submit({"cause": "a", "evidence": ["ref-1"]}),
    )
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf, max_tool_calls=1), shelf)

    assert isinstance(result, AgentSuccess), result
    assert shelf.seen == [("lookup", "a")]
    assert result.tool_calls[-1].error_code == "TOOL_BUDGET_EXHAUSTED"


async def test_the_model_call_cap_ends_the_run(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(calls(("lookup", {"key": "a"})), calls(("lookup", {"key": "b"})))
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf, max_model_calls=2), shelf)

    assert isinstance(result, AgentFailure), result
    assert result.kind is ModelFailureKind.BUDGET_EXCEEDED
    assert len(gemini.requests) == 2


async def test_the_token_budget_is_summed_over_the_rounds_and_ends_the_run(
    runner: AdkAgentRunner, shelf: Shelf, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(
        calls(("lookup", {"key": "a"}), tokens=400),
        calls(("lookup", {"key": "b"}), tokens=600),
        submit({"cause": "never asked", "evidence": []}),
    )
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf, max_tokens=1000), shelf)

    assert isinstance(result, AgentFailure), result
    assert (result.kind, result.detail) == (
        ModelFailureKind.BUDGET_EXCEEDED,
        "used 1000 of 1000 tokens",
    )
    assert shelf.seen == [("lookup", "a")]  # the round that spent the last token calls nothing
    assert result.tool_calls[-1].error_code == "TOKEN_BUDGET_EXHAUSTED"
    assert (len(gemini.requests), gemini.unused_replies) == (2, 1)
    assert records.rows[-1].stop_reason == "BUDGET_EXCEEDED"


async def test_a_result_submitted_by_the_round_that_crosses_the_token_budget_is_kept(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    ScriptedGemini(submit({"cause": "a", "evidence": []}, tokens=1200)).install(monkeypatch)

    result = await runner.run(request(shelf, max_tokens=1000), shelf)

    assert isinstance(result, AgentSuccess), result


async def test_no_closing_call_is_made_once_the_tokens_are_spent(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(says("It is torn.", tokens=1200))
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf, max_tokens=1000), shelf)

    assert isinstance(result, AgentFailure), result
    assert result.kind is ModelFailureKind.BUDGET_EXCEEDED
    assert len(gemini.requests) == 1


async def test_a_plain_text_ending_is_turned_into_the_typed_result(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(
        calls(("lookup", {"key": "a"})),
        says("It is torn."),
        says(json.dumps({"cause": "torn", "evidence": ["ref-1"]})),
    )
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf), shelf)

    assert isinstance(result, AgentSuccess), result
    assert result.used_fallback
    # The closing call sees the refs it may cite.
    assert "ref-1" in json.dumps(gemini.requests[-1])


async def test_invented_evidence_is_sent_back_once_and_can_be_corrected(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(
        calls(("lookup", {"key": "a"})),
        submit({"cause": "torn", "evidence": ["ref-99"]}),
        submit({"cause": "torn", "evidence": ["ref-1"]}),
    )
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf), shelf)

    assert isinstance(result, AgentSuccess), result
    assert result.value.evidence == ["ref-1"]
    assert gemini.tool_results()[-1]["error"] == {
        "code": "INVALID_RESULT",
        "message": "cite only refs you received",
    }


async def test_the_fallback_needs_a_model_call_of_its_own(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(calls(("lookup", {"key": "a"})), says("It is torn."))
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf, max_model_calls=2), shelf)

    assert isinstance(result, AgentFailure), result
    assert result.kind is ModelFailureKind.BUDGET_EXCEEDED
    assert (result.model_calls, len(gemini.requests)) == (2, 2)


async def test_the_fallback_is_one_call_even_when_its_answer_is_invalid(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = ScriptedGemini(says("It is torn.", tokens=100), says("not json", tokens=100))
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf, max_model_calls=2), shelf)

    assert isinstance(result, AgentFailure), result
    assert result.kind is ModelFailureKind.INVALID_OUTPUT
    assert (result.model_calls, len(gemini.requests)) == (2, 2)
    assert result.usage.total_tokens == 200


async def test_a_failed_tool_is_a_value_without_anything_to_cite(
    runner: AdkAgentRunner, shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    def conclude(gemini: ScriptedGemini) -> Json:
        assert gemini.evidence_refs() == []
        return submit({"cause": "no such item", "evidence": []})

    gemini = ScriptedGemini(calls(("lookup", {"key": "missing"})), conclude)
    gemini.install(monkeypatch)

    result = await runner.run(request(shelf), shelf)

    assert isinstance(result, AgentSuccess), result
    assert result.tool_calls[0].evidence_ref == "ref-1"  # still in the audit
    assert gemini.tool_results() == [
        {"ok": False, "error": {"code": "NOT_FOUND", "message": "Nothing found."}}
    ]


async def test_a_run_past_its_wall_clock_is_a_timeout(
    runner: AdkAgentRunner, shelf: Shelf, records: Records, monkeypatch: pytest.MonkeyPatch
) -> None:
    ScriptedGemini(calls(("lookup", {"key": "slow"}))).install(monkeypatch)

    result = await runner.run(request(shelf, timeout_s=1.0), shelf)

    assert isinstance(result, AgentFailure), result
    assert result.kind is ModelFailureKind.TIMEOUT
    assert records.rows[-1].stop_reason == "TIMEOUT"
