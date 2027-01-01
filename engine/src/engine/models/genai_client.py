"""`GenAIModelClient`: `ModelClient` on `google-genai` against the Gemini API.

The only module that imports `google.genai`. It also exports the few request
builders the ADK adapter needs (`build_generate_config`, `user_text_content`,
`function_declaration`, `API_ERRORS`), so ADK's `google.genai` vocabulary stays here too.

Request layout (implicit caching): system instruction = engine system prompt + graph
instructions (stable), response schema in the config (stable), then the volatile context parts.
"""

import asyncio
import math
from collections.abc import Sequence
from dataclasses import replace
from typing import Any, ClassVar

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, SecretStr

from engine.domain.clock import Clock
from engine.models.audit import ModelCallRecorder
from engine.models.audit_records import structured_call_record
from engine.models.port import (
    Capabilities,
    ContentPart,
    ImagePart,
    ModelFailure,
    ModelFailureKind,
    ModelNotConfigured,
    ModelResult,
    StructuredRequest,
    TextPart,
    Usage,
)
from engine.models.prompts import REPAIR_INSTRUCTION
from engine.models.structured_output import (
    InvalidOutput,
    RawGeneration,
    after_repair,
    compose_system_instruction,
    interpret_generation,
    json_schema_for,
    without_repair,
)
from engine.models.tiers import TierConfig, TierTable, require_tier
from engine.observability.logging import get_logger

log = get_logger(__name__)

# Transport and API faults a Gemini call can raise; `api_error_failure` classifies them.
# google-genai switches to aiohttp when it is installed; a unit test asserts it is absent so
# these stay the complete set.
API_ERRORS: tuple[type[Exception], ...] = (genai_errors.APIError, httpx.TransportError)
# Status codes worth retrying later; every other 4xx means this request can never succeed.
TRANSIENT_STATUS_CODES = frozenset({408, 429})

# One threshold for every text harm category, per tier.
SAFETY_CATEGORIES: tuple[types.HarmCategory, ...] = (
    types.HarmCategory.HARM_CATEGORY_HARASSMENT,
    types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
    types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
    types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
)
GEMINI_MAX_CONTEXT_TOKENS = 1_048_576
# The Gemini API rejects (400 INVALID_ARGUMENT) any request whose deadline is below 10 s, and
# google-genai sends `HttpOptions.timeout` as that deadline (`X-Server-Timeout`, rounded up).
# Our budgets (tier timeout, agent wall clock) are shorter and enforced with `asyncio.timeout`
# in the adapters; the HTTP deadline is only a backstop and never goes below the minimum.
GEMINI_MIN_DEADLINE_S = 10
# Re-exported for the ADK adapter (it may not import google.genai).
type FunctionDeclaration = types.FunctionDeclaration
type GeminiClient = genai.Client


class GenAIModelClient:
    """Structured calls with schema-constrained JSON, re-validation, and one repair attempt."""

    capabilities: ClassVar[Capabilities] = Capabilities(
        structured_output=True,
        image_input=True,
        tool_calling=True,
        parallel_tools=True,
        context_caching=True,
        max_context_tokens=GEMINI_MAX_CONTEXT_TOKENS,
    )

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        tiers: TierTable,
        recorder: ModelCallRecorder,
        clock: Clock,
    ) -> None:
        self._api_key = api_key
        self._tiers = tiers
        self._recorder = recorder
        self._clock = clock
        self._client: genai.Client | None = None

    async def aclose(self) -> None:
        """Close the HTTP connection pool (if a call ever opened one)."""
        if self._client is not None:
            await close_gemini_client(self._client)
            self._client = None

    async def structured[T: BaseModel](self, req: StructuredRequest[T]) -> ModelResult[T]:
        tier = effective_tier(require_tier(self._tiers, req.tier), req.timeout_s)
        client = self._require_client()
        config = build_generate_config(
            tier,
            system_instruction=compose_system_instruction(req),
            response_json_schema=dict(req.response_schema)
            if req.response_schema is not None
            else json_schema_for(req.output_schema),
        )
        contents = [types.Content(role="user", parts=build_parts(req.context))]
        started = self._clock.now()
        first = await self._generate(client, tier, contents, config)
        attempts = 1
        result: ModelResult[T]
        if isinstance(first, ModelFailure):
            result = first
        else:
            interpretation = interpret_generation(first, req.output_schema)
            if isinstance(interpretation, InvalidOutput) and not req.repair:
                result = without_repair(interpretation)
            elif isinstance(interpretation, InvalidOutput):
                attempts = 2
                repair_contents = [*contents, *repair_turns(interpretation)]
                second = await self._generate(client, tier, repair_contents, config)
                retried = (
                    second
                    if isinstance(second, ModelFailure)
                    else interpret_generation(second, req.output_schema)
                )
                result = after_repair(interpretation, retried)
            else:
                result = interpretation
        latency_ms = int((self._clock.now() - started).total_seconds() * 1000)
        await self._recorder.record(
            structured_call_record(
                req=req, tier=tier, result=result, latency_ms=latency_ms, attempts=attempts
            )
        )
        log.info(
            "model.structured",
            tier=tier.tier.value,
            model_id=tier.model_id,
            outcome="ok" if not isinstance(result, ModelFailure) else result.kind.value,
            attempts=attempts,
            latency_ms=latency_ms,
        )
        return result

    def _require_client(self) -> genai.Client:
        if self._api_key is None:
            raise ModelNotConfigured("GOOGLE_API_KEY is not set; the Gemini adapters need it.")
        if self._client is None:
            self._client = new_gemini_client(self._api_key)
        return self._client

    async def _generate(
        self,
        client: genai.Client,
        tier: TierConfig,
        contents: list[types.Content],
        config: types.GenerateContentConfig,
    ) -> RawGeneration | ModelFailure:
        try:
            async with asyncio.timeout(tier.timeout_s):
                response = await client.aio.models.generate_content(
                    model=tier.model_id, contents=contents, config=config
                )
        except TimeoutError:
            return ModelFailure(
                kind=ModelFailureKind.TIMEOUT,
                detail=f"no response within {tier.timeout_s}s",
                model_id=tier.model_id,
            )
        except API_ERRORS as error:
            return api_error_failure(error, model_id=tier.model_id)
        return to_raw_generation(response, model_id=tier.model_id)


def new_gemini_client(api_key: SecretStr) -> GeminiClient:
    """One client (and HTTP pool) per adapter; reused across calls, closed by `aclose`."""
    return genai.Client(api_key=api_key.get_secret_value())


async def close_gemini_client(client: GeminiClient) -> None:
    await client.aio.aclose()


def effective_tier(tier: TierConfig, timeout_s: float | None) -> TierConfig:
    """The tier with its timeout lowered to a caller's cap (never raised)."""
    if timeout_s is None or timeout_s >= tier.timeout_s:
        return tier
    return replace(tier, timeout_s=timeout_s)


# --- request building (pure; also used by the ADK adapter) --------------------------------


def build_generate_config(
    tier: TierConfig,
    *,
    system_instruction: str | None = None,
    response_json_schema: dict[str, Any] | None = None,
    only_function: str | None = None,
) -> types.GenerateContentConfig:
    """Tier settings as a Gemini config: temperature, token cap, thinking, safety, and the
    HTTP deadline (clamped to Gemini's minimum; see `http_deadline_ms`). `only_function`: the
    model must answer by calling that function (function-calling mode ANY), so
    its declared parameters schema, enums included, is followed."""
    thinking = (
        types.ThinkingConfig(thinking_level=types.ThinkingLevel(tier.thinking_level.upper()))
        if tier.thinking_level is not None
        else None
    )
    return types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=tier.temperature,
        max_output_tokens=tier.max_output_tokens,
        thinking_config=thinking,
        safety_settings=[
            types.SafetySetting(
                category=category, threshold=types.HarmBlockThreshold(tier.safety_threshold)
            )
            for category in SAFETY_CATEGORIES
        ],
        response_mime_type="application/json" if response_json_schema is not None else None,
        response_json_schema=response_json_schema,
        http_options=types.HttpOptions(timeout=http_deadline_ms(tier.timeout_s)),
        tool_config=types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode=types.FunctionCallingConfigMode.ANY,
                allowed_function_names=[only_function],
            )
        )
        if only_function is not None
        else None,
    )


def http_deadline_ms(budget_s: float) -> int:
    """The HTTP/server deadline for a call whose own budget is `budget_s`: whole seconds, at
    least Gemini's minimum. The budget itself is enforced by the caller's `asyncio.timeout`."""
    return max(math.ceil(budget_s), GEMINI_MIN_DEADLINE_S) * 1000


def build_parts(context: Sequence[ContentPart]) -> list[types.Part]:
    parts: list[types.Part] = []
    for part in context:
        match part:
            case TextPart(text=text):
                parts.append(types.Part.from_text(text=text))
            case ImagePart(data=data, mime_type=mime_type):
                parts.append(types.Part.from_bytes(data=data, mime_type=mime_type))
    return parts


def repair_turns(invalid: InvalidOutput) -> list[types.Content]:
    """The failed answer as the model's turn (omitted when empty), then the errors as the
    user's."""
    ask = user_text_content(REPAIR_INSTRUCTION.format(errors=invalid.detail))
    if not invalid.text:
        return [ask]
    return [types.Content(role="model", parts=[types.Part.from_text(text=invalid.text)]), ask]


def user_text_content(text: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part.from_text(text=text)])


def function_declaration(
    *, name: str, description: str, parameters_json_schema: dict[str, Any]
) -> FunctionDeclaration:
    return types.FunctionDeclaration(
        name=name, description=description, parameters_json_schema=parameters_json_schema
    )


# --- response translation (pure) ----------------------------------------------------------


def to_raw_generation(response: types.GenerateContentResponse, *, model_id: str) -> RawGeneration:
    """Copy what decides a response's meaning; thought parts are never treated as output."""
    feedback = response.prompt_feedback
    block_reason = enum_name(feedback.block_reason) if feedback is not None else None
    candidate = response.candidates[0] if response.candidates else None
    finish_reason = enum_name(candidate.finish_reason) if candidate is not None else None
    text: str | None = None
    if candidate is not None and candidate.content is not None and candidate.content.parts:
        texts = [part.text for part in candidate.content.parts if part.text and not part.thought]
        text = "".join(texts) if texts else None
    return RawGeneration(
        model_id=response.model_version or model_id,
        prompt_block_reason=block_reason,
        finish_reason=finish_reason,
        text=text,
        usage=usage_from_metadata(response.usage_metadata),
    )


def usage_from_metadata(meta: types.GenerateContentResponseUsageMetadata | None) -> Usage:
    """Token counts; Gemini's prompt count already includes the cached tokens."""
    if meta is None:
        return Usage()
    return Usage(
        input_tokens=meta.prompt_token_count or 0,
        output_tokens=meta.candidates_token_count or 0,
        cached_tokens=meta.cached_content_token_count or 0,
        thinking_tokens=meta.thoughts_token_count or 0,
    )


def api_error_failure(error: Exception, *, model_id: str) -> ModelFailure:
    """Classify a transport or API fault (details keep the status only; messages may echo input).

    HTTP timeouts → `TIMEOUT`; 408/429/5xx and transport faults → `UNAVAILABLE`; any other
    4xx (bad key, unknown model id, invalid schema, oversized input) → `REJECTED`.
    """
    if isinstance(error, httpx.TimeoutException):
        return ModelFailure(
            kind=ModelFailureKind.TIMEOUT, detail="Gemini HTTP timeout", model_id=model_id
        )
    if isinstance(error, genai_errors.APIError):
        code = error.code
        transient = code >= 500 or code in TRANSIENT_STATUS_CODES
        if not transient:
            log.error("model.request_rejected", status=code, model_id=model_id)
        kind = ModelFailureKind.UNAVAILABLE if transient else ModelFailureKind.REJECTED
        return ModelFailure(kind=kind, detail=f"Gemini API error {code}", model_id=model_id)
    return ModelFailure(
        kind=ModelFailureKind.UNAVAILABLE,
        detail=f"Gemini transport error {type(error).__name__}",
        model_id=model_id,
    )


def enum_name(value: object) -> str | None:
    """`FinishReason.STOP` → `"STOP"`; unknown values from newer APIs arrive as plain strings."""
    if value is None:
        return None
    name = getattr(value, "name", None)
    return name if isinstance(name, str) else str(value)
