"""Optional drafting of input examples through the model gateway."""

from collections.abc import Callable

from pydantic import BaseModel, Field

from engine.domain.model_call import ModelPurpose
from engine.models.port import (
    ModelCallScope,
    ModelClient,
    ModelFailure,
    StructuredRequest,
    TextPart,
)
from engine.models.tiers import Tier


class _Samples(BaseModel):
    utterances: list[str] = Field(min_length=1, max_length=3)


class UtteranceService:
    def __init__(
        self, client: Callable[[], ModelClient], tenant_id: str, *, configured: bool
    ) -> None:
        self._client = client
        self._tenant_id = tenant_id
        self._configured = configured

    async def draft(self, context: str, *, actor: str) -> tuple[str, ...]:
        if not self._configured:
            return ()
        result = await self._client().structured(
            StructuredRequest(
                tier=Tier.UNDERSTANDING,
                output_schema=_Samples,
                instructions=(
                    "Write one to three short synthetic customer replies for the described "
                    "workflow "
                    "route. Do not invent realistic personal identifiers or act on the workflow."
                ),
                context=(TextPart(context),),
                scope=ModelCallScope(
                    tenant_id=self._tenant_id,
                    purpose=ModelPurpose.UNDERSTANDING,
                    prompt_ref="builder.test-utterances@1",
                    author=actor,
                ),
            )
        )
        if isinstance(result, ModelFailure):
            return ()
        return tuple(text.strip() for text in result.value.utterances if text.strip())
