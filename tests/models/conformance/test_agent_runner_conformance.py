"""`AgentRunner` conformance against real Gemini. Outcomes only."""

from collections.abc import Sequence
from dataclasses import replace

import pytest
from pydantic import BaseModel, Field

from engine.bootstrap import build_tier_table
from engine.models.adk_agent_runner import AdkAgentRunner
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
    NoAgentTools,
)
from engine.settings import Settings
from tests.models.conformance.conftest import CollectingRecorder
from tests.models.helpers import binding_scope

pytestmark = pytest.mark.model


class OrderQuery(BaseModel):
    order_ref: str = Field(description="the order reference, e.g. ORD-1")


class OrderStatus(BaseModel):
    order_ref: str
    status: str


class StatusAnswer(BaseModel):
    order_ref: str
    status: str = Field(description="the status exactly as the tool returned it")
    confidence: float = Field(ge=0.0, le=1.0)


STATUS = {"ORD-1": "SHIPPED", "ORD-2": "PENDING", "ORD-3": "CANCELLED"}


class OrderToolset:
    """A tiny read-only toolset; counts calls so tests can check budgets."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def specs(self) -> Sequence[AgentToolSpec]:
        return [
            AgentToolSpec(
                name="get_order_status",
                description="Look up the current status of one order by its reference.",
                request_model=OrderQuery,
            )
        ]

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        assert isinstance(args, OrderQuery)
        self.calls.append(args.order_ref)
        status = STATUS.get(args.order_ref)
        if status is None:
            return AgentToolFailure(code="NOT_FOUND", message="No such order.")
        return AgentToolSuccess(
            data=OrderStatus(order_ref=args.order_ref, status=status),
            evidence_ref=f"call-{len(self.calls)}",
        )


def request(
    text: str, *, max_tool_calls: int = 4, max_model_calls: int = 6, timeout_s: float = 20.0
) -> AgentRequest[StatusAnswer]:
    return AgentRequest(
        tier=Tier.UNDERSTANDING,
        output_schema=StatusAnswer,
        instructions="Answer questions about order status using the tools; never guess.",
        input=text,
        budget=AgentBudget(
            max_tool_calls=max_tool_calls, max_model_calls=max_model_calls, timeout_s=timeout_s
        ),
        scope=binding_scope(),
    )


async def test_agent_calls_a_tool_and_submits_a_typed_result(
    agent_runner: AdkAgentRunner, recorder: CollectingRecorder
) -> None:
    toolset = OrderToolset()

    result = await agent_runner.run(request("What is the status of order ORD-2?"), toolset)

    assert isinstance(result, AgentSuccess), result
    assert toolset.calls == ["ORD-2"]
    assert result.value.status == "PENDING"
    assert [call.evidence_ref for call in result.tool_calls] == ["call-1"]
    assert result.usage.input_tokens > 0
    assert recorder.records[-1].response["tool_calls"] == [
        {
            "seq": 1,
            "name": "get_order_status",
            "ok": True,
            "evidence_ref": "call-1",
            "error_code": None,
        }
    ]


async def test_tool_call_budget_is_enforced(agent_runner: AdkAgentRunner) -> None:
    toolset = OrderToolset()

    result = await agent_runner.run(
        request("Give me the status of ORD-1, then ORD-2, then ORD-3.", max_tool_calls=1),
        toolset,
    )

    assert len(toolset.calls) <= 1
    # Refused attempts are recorded too ; only
    # one call may have run, and every other one was refused for the budget.
    ran = [call for call in result.tool_calls if call.error_code != "TOOL_BUDGET_EXHAUSTED"]
    assert len(ran) <= 1
    assert all(
        not call.ok for call in result.tool_calls if call.error_code == "TOOL_BUDGET_EXHAUSTED"
    )
    if isinstance(result, AgentFailure):
        assert result.kind in {ModelFailureKind.BUDGET_EXCEEDED, ModelFailureKind.TIMEOUT}


async def test_model_call_cap_stops_the_run(agent_runner: AdkAgentRunner) -> None:
    # One round trip is spent asking for the tool; the second one would exceed the cap.
    result = await agent_runner.run(
        request("What is the status of order ORD-3?", max_model_calls=1), OrderToolset()
    )

    assert isinstance(result, AgentFailure), result
    assert result.kind is ModelFailureKind.BUDGET_EXCEEDED


async def test_a_checked_result_is_kept_when_no_model_call_is_left(
    agent_runner: AdkAgentRunner,
) -> None:
    """With the one model call spent, a result the check flags is accepted,
    never sent back past `max_model_calls` (which would lose it to the call limit)."""
    flagged = replace(
        request("Order ORD-1 is SHIPPED. Submit that status now.", max_model_calls=1),
        check=lambda _answer: "the status is not listed",
        forced_submit=True,
    )

    result = await agent_runner.run(flagged, NoAgentTools())

    assert isinstance(result, AgentSuccess), result
    assert result.model_calls == 1


async def test_wall_clock_budget_is_a_timeout(
    agent_runner: AdkAgentRunner, recorder: CollectingRecorder
) -> None:
    result = await agent_runner.run(
        request("What is the status of order ORD-1?", timeout_s=0.05), OrderToolset()
    )

    assert isinstance(result, AgentFailure), result
    assert result.kind is ModelFailureKind.TIMEOUT
    assert recorder.records[-1].stop_reason == "TIMEOUT"


async def test_a_model_override_runs_and_is_audited_with_its_own_model_id(
    agent_runner: AdkAgentRunner, recorder: CollectingRecorder, settings: Settings
) -> None:
    # A fallback model of a chain runs under the same tier label; the audit row
    # names the model that actually answered.
    primary = build_tier_table(settings.models)[Tier.UNDERSTANDING]
    override = replace(primary, model_id=settings.models.binding.model_id)

    result = await agent_runner.run(
        replace(request("What is the status of order ORD-1?"), model=override), OrderToolset()
    )

    assert isinstance(result, AgentSuccess), result
    assert result.model_id == override.model_id
    assert recorder.records[-1].model_id == override.model_id
    assert recorder.records[-1].tier is Tier.UNDERSTANDING
