"""Shared builders for model-gateway tests (schemas, scopes, tiers). No model fakes."""

from uuid import UUID

from pydantic import BaseModel, Field

from engine.models.port import ModelCallScope, ModelPurpose
from engine.models.tiers import ThinkingLevel, Tier, TierConfig

CONVERSATION_ID = UUID("0192f000-0000-7000-8000-000000000001")


class Sentiment(BaseModel):
    label: str = Field(description="one of: positive, negative, neutral")
    confidence: float = Field(ge=0.0, le=1.0)


def binding_scope() -> ModelCallScope:
    return ModelCallScope(
        tenant_id="tenant-a",
        purpose=ModelPurpose.UNDERSTANDING,
        prompt_ref="test@1:sentiment",
        conversation_id=CONVERSATION_ID,
    )


def tier_config(
    tier: Tier = Tier.UNDERSTANDING,
    *,
    thinking_level: ThinkingLevel | None = "low",
    max_output_tokens: int = 512,
    timeout_s: float = 8.0,
) -> TierConfig:
    return TierConfig(
        tier=tier,
        model_id="gemini-test-flash",
        thinking_level=thinking_level,
        temperature=0.0,
        max_output_tokens=max_output_tokens,
        timeout_s=timeout_s,
        safety_threshold="BLOCK_ONLY_HIGH",
    )
