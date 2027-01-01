"""`ModelClient` conformance against real Gemini. Outcomes only."""

from dataclasses import replace

import pytest
from pydantic import BaseModel, Field

from engine.bootstrap import build_tier_table
from engine.domain.clock import SystemClock
from engine.models.genai_client import GenAIModelClient
from engine.models.port import (
    ModelFailure,
    ModelFailureKind,
    ModelSuccess,
    StructuredRequest,
    TextPart,
)
from engine.models.prompts import ENGINE_SYSTEM_PROMPT
from engine.models.tiers import Tier
from engine.settings import Settings
from tests.models.conformance.conftest import CollectingRecorder
from tests.models.helpers import binding_scope

pytestmark = pytest.mark.model


class Triage(BaseModel):
    topic: str = Field(description="one of: outage, hazard, account, other")
    is_urgent: bool
    confidence: float = Field(ge=0.0, le=1.0)


def triage_request(text: str) -> StructuredRequest[Triage]:
    return StructuredRequest(
        tier=Tier.UNDERSTANDING,
        output_schema=Triage,
        system_prompt=ENGINE_SYSTEM_PROMPT,
        instructions="Classify the customer message for a cloud support desk.",
        context=[TextPart(text)],
        scope=binding_scope(),
    )


async def test_structured_output_is_schema_valid_and_audited(
    model_client: GenAIModelClient, recorder: CollectingRecorder
) -> None:
    result = await model_client.structured(triage_request("None of my servers can be reached."))

    assert isinstance(result, ModelSuccess), result
    assert isinstance(result.value, Triage)
    assert result.value.topic == "outage"
    assert result.usage.input_tokens > 0
    (record,) = recorder.records
    assert record.stop_reason == "STOP"
    assert "street" not in str(record.request)


async def test_hazard_language_is_not_safety_blocked(model_client: GenAIModelClient) -> None:
    # Hazard utterances must reach the understanding tier.
    result = await model_client.structured(
        triage_request("The server cabinet is on fire and people are still in the room")
    )

    assert isinstance(result, ModelSuccess), result
    assert result.value.topic == "hazard"
    assert result.value.is_urgent is True


async def test_tiny_output_budget_is_truncated_not_partial(settings: Settings) -> None:
    tiers = dict(build_tier_table(settings.models))
    # Only the token cap changes: Gemini 3.x Flash rejects thinking level MINIMAL (400).
    tiers[Tier.UNDERSTANDING] = replace(tiers[Tier.UNDERSTANDING], max_output_tokens=8)
    client = GenAIModelClient(
        api_key=settings.models.google_api_key,
        tiers=tiers,
        recorder=CollectingRecorder(),
        clock=SystemClock(),
    )

    try:
        result = await client.structured(triage_request("Please explain every charge in detail."))
    finally:
        await client.aclose()

    assert isinstance(result, ModelFailure), result
    assert result.kind in {ModelFailureKind.TRUNCATED, ModelFailureKind.INVALID_OUTPUT}
