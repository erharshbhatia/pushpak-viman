"""ADK adapter translation on ADK-shaped events and tool declarations (no model)."""

from collections.abc import Sequence

import pytest
from google.adk.events.event import Event
from google.adk.events.event_actions import EventActions
from google.genai import types
from pydantic import BaseModel

from engine.domain.clock import FrozenClock
from engine.models.adk_agent_runner import (
    AdkAgentRunner,
    SubmitResultTool,
    ToolsetTool,
    observe_event,
    output_discipline,
)
from engine.models.agent_run import AgentRunState
from engine.models.audit import NoOpModelCallRecorder
from engine.models.genai_client import GenAIModelClient
from engine.models.port import AgentBudget, AgentRequest, ModelNotConfigured
from engine.models.prompts import AGENT_OUTPUT_DISCIPLINE, SUBMIT_ONLY_DISCIPLINE
from engine.models.tiers import Tier
from engine.models.toolset import (
    AgentToolResult,
    AgentToolSpec,
    AgentToolSuccess,
    NoAgentTools,
)
from tests.models.helpers import Sentiment, binding_scope, tier_config


class Query(BaseModel):
    key: str


class Answer(BaseModel):
    value: int


SPEC = AgentToolSpec(name="lookup", description="Look up a value.", request_model=Query)


class OneTool:
    def specs(self) -> Sequence[AgentToolSpec]:
        return [SPEC]

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        return AgentToolSuccess(data=Answer(value=1))


def new_state() -> AgentRunState[Sentiment]:
    return AgentRunState(
        specs=[SPEC],
        output_schema=Sentiment,
        budget=AgentBudget(max_tool_calls=4, max_model_calls=6, timeout_s=3.0),
    )


def model_event(
    *,
    parts: list[types.Part],
    finish: types.FinishReason | None = types.FinishReason.STOP,
    usage: bool = True,
) -> Event:
    return Event(
        author="engine_agent",
        content=types.Content(role="model", parts=parts),
        finish_reason=finish,
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=40, candidates_token_count=6, cached_content_token_count=32
        )
        if usage
        else None,
    )


def test_model_turns_add_usage_and_text() -> None:
    state = new_state()

    observe_event(state, model_event(parts=[types.Part.from_text(text="thinking out loud")]))
    observe_event(
        state,
        model_event(
            parts=[types.Part(function_call=types.FunctionCall(name="lookup", args={"key": "a"}))]
        ),
    )

    assert state.model_calls == 2
    assert state.usage.input_tokens == 80
    assert state.usage.cached_tokens == 64


def test_function_response_and_user_events_are_not_model_turns() -> None:
    state = new_state()
    response = Event(
        author="engine_agent",
        content=types.Content(
            role="user",
            parts=[types.Part.from_function_response(name="lookup", response={"ok": True})],
        ),
        actions=EventActions(skip_summarization=True),
    )
    user = Event(author="user", content=types.Content(role="user", parts=[]))

    observe_event(state, response)
    observe_event(state, user)

    assert state.model_calls == 0


def test_adk_error_events_without_usage_are_ignored() -> None:
    state = new_state()

    observe_event(
        state,
        Event(author="engine_agent", error_code="LlmCallsLimitExceededError", error_message="x"),
    )

    assert state.model_calls == 0


def test_safety_error_event_marks_the_run_blocked() -> None:
    state = new_state()

    observe_event(state, Event(author="engine_agent", error_code="SAFETY"))

    assert state.safety_finish == "SAFETY"


def test_toolset_tool_declares_flat_request_schema() -> None:
    tool = ToolsetTool(SPEC, OneTool(), new_state())

    declaration = tool._get_declaration()

    assert declaration.name == "lookup"
    assert declaration.description == "Look up a value."
    assert declaration.parameters_json_schema is not None
    assert declaration.parameters_json_schema["required"] == ["key"]


def test_submit_tool_parameters_are_the_output_schema() -> None:
    declaration = SubmitResultTool(Sentiment, new_state())._get_declaration()

    assert declaration.name == "submit_result"
    assert declaration.parameters_json_schema is not None
    assert set(declaration.parameters_json_schema["properties"]) == {"label", "confidence"}


def test_a_run_with_tools_is_told_to_gather_first() -> None:
    assert output_discipline([SPEC]) == AGENT_OUTPUT_DISCIPLINE


def test_a_run_without_tools_is_told_to_submit_directly() -> None:
    # Naming tools the run does not have only made the model deliberate longer.
    discipline = output_discipline(NoAgentTools().specs())

    assert discipline == SUBMIT_ONLY_DISCIPLINE
    assert "tools" not in discipline


async def test_run_without_api_key_fails_only_when_called(frozen_clock: FrozenClock) -> None:
    tiers = {Tier.UNDERSTANDING: tier_config()}
    recorder = NoOpModelCallRecorder()
    runner = AdkAgentRunner(
        api_key=None,
        tiers=tiers,
        fallback=GenAIModelClient(api_key=None, tiers=tiers, recorder=recorder, clock=frozen_clock),
        recorder=recorder,
        clock=frozen_clock,
    )
    request = AgentRequest(
        tier=Tier.UNDERSTANDING,
        output_schema=Sentiment,
        instructions="Decide.",
        input="hello",
        budget=AgentBudget(max_tool_calls=4, max_model_calls=6, timeout_s=3.0),
        scope=binding_scope(),
    )

    with pytest.raises(ModelNotConfigured):
        await runner.run(request, OneTool())
