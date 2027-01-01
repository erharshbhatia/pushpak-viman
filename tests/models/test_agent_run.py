"""Agent-run guards and translations (vendor-free part of the ADK adapter).

The toolset here is a stand-in for a *tool* source (like `ScopedToolGateway`); no model is faked.
"""

from collections.abc import Sequence
from uuid import UUID

import pytest
from pydantic import BaseModel

from engine.models.agent_run import (
    SUBMIT_TOOL_NAME,
    AgentRunState,
    NeedsFallback,
    inline_schema_refs,
    tool_payload,
)
from engine.models.audit_records import agent_run_record
from engine.models.port import (
    AgentBudget,
    AgentFailure,
    AgentRequest,
    AgentSuccess,
    AgentToolCallRecord,
    ModelFailureKind,
    Usage,
)
from engine.models.tiers import Tier
from engine.models.toolset import (
    AgentToolFailure,
    AgentToolResult,
    AgentToolSpec,
    AgentToolSuccess,
)
from tests.models.helpers import Sentiment, binding_scope, tier_config


class OpenQuery(BaseModel):
    key: str


class OpenAnswer(BaseModel):
    count: int


LOOKUP = AgentToolSpec(name="lookup", description="Count open items.", request_model=OpenQuery)


class CountingToolset:
    def __init__(self, *, raises: bool = False) -> None:
        self.calls: list[BaseModel] = []
        self._raises = raises

    def specs(self) -> Sequence[AgentToolSpec]:
        return [LOOKUP]

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        self.calls.append(args)
        if self._raises:
            raise RuntimeError("bug in toolset")
        return AgentToolSuccess(data=OpenAnswer(count=2), evidence_ref=f"call-{len(self.calls)}")


def new_state(max_tool_calls: int = 2) -> AgentRunState[Sentiment]:
    return AgentRunState(
        specs=[LOOKUP],
        output_schema=Sentiment,
        budget=AgentBudget(max_tool_calls=max_tool_calls, max_model_calls=4, timeout_s=3.0),
    )


def test_allow_listed_tools_run_until_the_budget_then_are_refused() -> None:
    state = new_state(max_tool_calls=2)

    assert state.admit("lookup") is None
    assert state.admit("lookup") is None
    refused = state.admit("lookup")

    assert refused == {
        "ok": False,
        "error": {
            "code": "TOOL_BUDGET_EXHAUSTED",
            "message": "No tool calls left. Call submit_result now with your best answer.",
        },
    }
    assert [(c.name, c.ok, c.error_code) for c in state.tool_calls] == [
        ("lookup", False, "TOOL_BUDGET_EXHAUSTED")
    ]


def test_tools_outside_the_allow_list_are_refused_and_not_counted() -> None:
    state = new_state(max_tool_calls=1)

    refused = state.admit("start_traversal")

    assert refused is not None
    assert refused["error"] == {
        "code": "TOOL_NOT_ALLOWED",
        "message": "start_traversal is not an available tool.",
    }
    assert state.admit("lookup") is None
    assert [(c.name, c.error_code) for c in state.tool_calls] == [
        ("start_traversal", "TOOL_NOT_ALLOWED")
    ]


def test_model_chosen_tool_names_are_truncated() -> None:
    state = new_state()

    state.admit("x" * 500)

    assert len(state.tool_calls[0].name) == 64


def test_submit_result_is_always_admitted_until_accepted() -> None:
    state = new_state(max_tool_calls=0)

    assert state.admit(SUBMIT_TOOL_NAME) is None
    state.submit({"label": "neutral", "confidence": 0.5})
    refused = state.admit(SUBMIT_TOOL_NAME)

    assert refused is not None
    assert refused["error"] == {
        "code": "ALREADY_SUBMITTED",
        "message": "The result was already submitted.",
    }


def test_reserved_submit_name_cannot_be_a_toolset_tool() -> None:
    with pytest.raises(ValueError, match="reserved"):
        AgentRunState(
            specs=[AgentToolSpec(name=SUBMIT_TOOL_NAME, description="", request_model=OpenQuery)],
            output_schema=Sentiment,
            budget=AgentBudget(max_tool_calls=1, max_model_calls=1, timeout_s=1),
        )


async def test_tool_calls_are_validated_called_and_recorded_with_evidence() -> None:
    state, toolset = new_state(), CountingToolset()

    payload = await state.run_tool(LOOKUP, toolset, {"key": "a"})

    assert payload == {"ok": True, "result": {"count": 2}}
    assert toolset.calls == [OpenQuery(key="a")]
    (record,) = state.tool_calls
    assert (record.seq, record.name, record.ok, record.evidence_ref) == (
        1,
        "lookup",
        True,
        "call-1",
    )


async def test_invalid_arguments_never_reach_the_toolset() -> None:
    state, toolset = new_state(), CountingToolset()

    payload = await state.run_tool(LOOKUP, toolset, {"wrong": 1})

    assert payload["ok"] is False
    assert toolset.calls == []
    assert state.tool_calls[0].error_code == "INVALID_ARGUMENTS"


async def test_a_raising_toolset_becomes_an_internal_tool_failure() -> None:
    state = new_state()

    payload = await state.run_tool(LOOKUP, CountingToolset(raises=True), {"key": "a"})

    assert payload == {"ok": False, "error": {"code": "INTERNAL", "message": "The tool failed."}}
    assert state.tool_calls[0].error_code == "INTERNAL"


def test_submit_validates_against_the_output_schema() -> None:
    state = new_state()

    rejected, accepted_first = state.submit({"label": "neutral", "confidence": 7})
    ok, accepted_second = state.submit({"label": "neutral", "confidence": 0.4})

    assert accepted_first is False
    assert rejected["ok"] is False
    assert accepted_second is True
    assert ok == {"ok": True}
    assert state.submitted == Sentiment(label="neutral", confidence=0.4)


def test_second_submission_in_the_same_turn_does_not_replace_the_first() -> None:
    state = new_state()
    state.submit({"label": "neutral", "confidence": 0.4})

    payload, accepted = state.submit({"label": "positive", "confidence": 0.9})

    assert accepted is False
    assert payload["ok"] is False
    assert state.submitted == Sentiment(label="neutral", confidence=0.4)


async def test_transcript_entries_are_clipped() -> None:
    state = new_state()
    state.observe_model_turn(usage=Usage(), finish_reason="STOP", text="y" * 5000)

    outcome = state.outcome(model_id="m")

    assert isinstance(outcome, NeedsFallback)
    assert len(outcome.transcript) < 2100
    assert outcome.transcript.endswith("[truncated]")


def test_submitted_value_is_success_with_summed_usage() -> None:
    state = new_state()
    state.observe_model_turn(
        usage=Usage(input_tokens=5, output_tokens=1), finish_reason="STOP", text=None
    )
    state.observe_model_turn(
        usage=Usage(input_tokens=7, cached_tokens=5), finish_reason="STOP", text=None
    )
    state.submit({"label": "positive", "confidence": 0.9})

    outcome = state.outcome(model_id="gemini-test-flash")

    assert isinstance(outcome, AgentSuccess)
    assert outcome.usage == Usage(input_tokens=12, output_tokens=1, cached_tokens=5)
    assert outcome.model_calls == 2
    assert outcome.used_fallback is False


def test_safety_finish_without_submission_is_safety_blocked() -> None:
    state = new_state()
    state.observe_model_turn(usage=Usage(), finish_reason="SAFETY", text=None)

    outcome = state.outcome(model_id="m")

    assert isinstance(outcome, AgentFailure)
    assert outcome.kind is ModelFailureKind.SAFETY_BLOCKED


def test_max_tokens_without_submission_is_truncated() -> None:
    state = new_state()
    state.observe_model_turn(usage=Usage(), finish_reason="MAX_TOKENS", text="partial")

    outcome = state.outcome(model_id="m")

    assert isinstance(outcome, AgentFailure)
    assert outcome.kind is ModelFailureKind.TRUNCATED


async def test_plain_text_ending_needs_the_transcript_fallback() -> None:
    state = new_state()
    await state.run_tool(LOOKUP, CountingToolset(), {"key": "a"})
    state.observe_model_turn(usage=Usage(), finish_reason="STOP", text="It is neutral.")

    outcome = state.outcome(model_id="m")

    assert isinstance(outcome, NeedsFallback)
    assert 'tool lookup({"key": "a"})' in outcome.transcript
    assert "agent: It is neutral." in outcome.transcript


def test_tool_payload_shapes() -> None:
    assert tool_payload(AgentToolSuccess(data=OpenAnswer(count=1))) == {
        "ok": True,
        "result": {"count": 1},
    }
    assert tool_payload(AgentToolFailure(code="NOT_FOUND", message="none")) == {
        "ok": False,
        "error": {"code": "NOT_FOUND", "message": "none"},
    }


class Inner(BaseModel):
    id: UUID


class Outer(BaseModel):
    items: list[Inner]
    main: Inner | None = None


class Node(BaseModel):
    children: list["Node"]


def test_schema_refs_are_inlined_for_function_declarations() -> None:
    flat = inline_schema_refs(Outer.model_json_schema())

    assert "$defs" not in flat
    assert "$ref" not in str(flat)
    assert flat["properties"]["items"]["items"]["properties"]["id"]["format"] == "uuid"


def test_recursive_schemas_are_rejected() -> None:
    with pytest.raises(ValueError, match="recursive"):
        inline_schema_refs(Node.model_json_schema())


def test_agent_run_record_holds_shape_not_input_text() -> None:
    request = AgentRequest(
        tier=Tier.UNDERSTANDING,
        output_schema=Sentiment,
        instructions="Decide.",
        input="customer says 5550123456",
        budget=AgentBudget(max_tool_calls=4, max_model_calls=6, timeout_s=3.0),
        scope=binding_scope(),
    )
    failure = AgentFailure(kind=ModelFailureKind.BUDGET_EXCEEDED, detail="too many")

    record = agent_run_record(
        req=request,
        tier=tier_config(),
        tool_names=["lookup"],
        result=failure,
        model_calls=7,
        latency_ms=40,
    )

    assert "5550123456" not in str(record.request)
    assert record.request["tools"] == ["lookup"]
    assert record.stop_reason == "BUDGET_EXCEEDED"
    assert record.response["model_calls"] == 7


def test_agent_run_record_keeps_evidence_refs_and_output_fields_not_values() -> None:
    request = AgentRequest(
        tier=Tier.UNDERSTANDING,
        output_schema=Sentiment,
        instructions="Decide.",
        input="hi",
        budget=AgentBudget(max_tool_calls=4, max_model_calls=6, timeout_s=3.0),
        scope=binding_scope(),
    )
    success = AgentSuccess(
        value=Sentiment(label="negative", confidence=0.6),
        tool_calls=(AgentToolCallRecord(seq=1, name="lookup", ok=True, evidence_ref="call-1"),),
        usage=Usage(),
        model_id="m",
        model_calls=2,
    )

    record = agent_run_record(
        req=request,
        tier=tier_config(),
        tool_names=["lookup"],
        result=success,
        model_calls=2,
        latency_ms=10,
    )

    assert record.stop_reason == "SUBMITTED"
    assert record.response["output_fields"] == ["confidence", "label"]
    assert "negative" not in str(record.response)
    assert record.response["tool_calls"] == [
        {"seq": 1, "name": "lookup", "ok": True, "evidence_ref": "call-1", "error_code": None}
    ]


def _neutral_only(value: Sentiment) -> str | None:
    return None if value.label == "neutral" else f"label {value.label} is not listed"


def test_a_check_sends_a_result_back_once_then_accepts_a_corrected_one() -> None:
    """A result naming an id its context does not list gets one corrected call."""
    state = AgentRunState(
        specs=[],
        output_schema=Sentiment,
        budget=AgentBudget(max_tool_calls=0, max_model_calls=2, timeout_s=3.0),
        check=_neutral_only,
    )

    rejected, accepted_first = state.submit({"label": "positive", "confidence": 0.9})
    ok, accepted_second = state.submit({"label": "neutral", "confidence": 0.4})

    assert accepted_first is False
    assert rejected == {
        "ok": False,
        "error": {"code": "INVALID_RESULT", "message": "label positive is not listed"},
    }
    assert (ok, accepted_second) == ({"ok": True}, True)
    assert state.submitted == Sentiment(label="neutral", confidence=0.4)
    assert state.corrections == 1


def test_a_result_failing_the_check_twice_is_accepted_as_it_is() -> None:
    """The check never makes a run fail: the caller treats what it flags as absent."""
    state = AgentRunState(
        specs=[],
        output_schema=Sentiment,
        budget=AgentBudget(max_tool_calls=0, max_model_calls=2, timeout_s=3.0),
        check=_neutral_only,
    )
    state.submit({"label": "positive", "confidence": 0.9})

    payload, accepted = state.submit({"label": "positive", "confidence": 0.8})

    assert (payload, accepted) == ({"ok": True}, True)
    assert state.submitted == Sentiment(label="positive", confidence=0.8)


def test_a_result_failing_the_check_is_accepted_when_no_model_call_is_left() -> None:
    """A schema-error retry used the second call; sending the result back
    for an id correction then went past `max_model_calls` (LlmCallsLimitExceededError, so the
    reading was Unread). With no call left the result is accepted; the caller treats what
    the check flags as absent."""
    state = AgentRunState(
        specs=[],
        output_schema=Sentiment,
        budget=AgentBudget(max_tool_calls=0, max_model_calls=2, timeout_s=3.0),
        check=_neutral_only,
    )
    state.observe_model_turn(usage=Usage(), finish_reason="STOP", text=None)
    rejected, first = state.submit({"label": "positive"})  # a schema error: no confidence
    state.observe_model_turn(usage=Usage(), finish_reason="STOP", text=None)

    payload, accepted = state.submit({"label": "positive", "confidence": 0.9})

    assert first is False
    assert "INVALID_RESULT" in str(rejected)
    assert (payload, accepted) == ({"ok": True}, True)
    assert state.corrections == 0
