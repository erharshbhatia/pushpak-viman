"""Gemini request building: tier → config, prompt layout, parts, repair turns, audit shape."""

import asyncio
import dataclasses
import importlib.util

import httpx
import pytest
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import SecretStr

from engine.domain.clock import FrozenClock
from engine.models import genai_client
from engine.models.audit import ModelCallRecord, NoOpModelCallRecorder
from engine.models.audit_records import redacted_request_shape, structured_call_record
from engine.models.genai_client import (
    GEMINI_MIN_DEADLINE_S,
    GenAIModelClient,
    api_error_failure,
    build_generate_config,
    build_parts,
    effective_tier,
    function_declaration,
    http_deadline_ms,
    repair_turns,
)
from engine.models.port import (
    ImagePart,
    ModelFailure,
    ModelFailureKind,
    ModelNotConfigured,
    ModelSuccess,
    StructuredRequest,
    TextPart,
    Usage,
)
from engine.models.structured_output import (
    InvalidOutput,
    compose_system_instruction,
    json_schema_for,
)
from engine.models.tiers import Tier
from tests.models.helpers import Sentiment, binding_scope, tier_config


def sentiment_request(*, context: list[TextPart | ImagePart]) -> StructuredRequest[Sentiment]:
    return StructuredRequest(
        tier=Tier.UNDERSTANDING,
        output_schema=Sentiment,
        system_prompt="ENGINE RULES",
        instructions="Classify the customer's sentiment.",
        context=context,
        scope=binding_scope(),
    )


def test_config_carries_tier_settings_and_json_schema() -> None:
    schema = json_schema_for(Sentiment)

    config = build_generate_config(
        tier_config(max_output_tokens=256, timeout_s=2.5),
        system_instruction="prefix",
        response_json_schema=schema,
    )

    assert config.temperature == 0.0
    assert config.max_output_tokens == 256
    assert config.system_instruction == "prefix"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == schema
    assert config.thinking_config is not None
    assert config.thinking_config.thinking_level is types.ThinkingLevel.LOW
    assert config.http_options is not None
    # A 2.5 s budget is ours to enforce; Gemini is sent its 10 s minimum deadline.
    assert config.http_options.timeout == 10_000


@pytest.mark.parametrize(
    ("budget_s", "deadline_ms"),
    [(0.5, 10_000), (3.0, 10_000), (8.0, 10_000), (10.0, 10_000), (20.5, 21_000), (60.0, 60_000)],
)
def test_http_deadline_is_whole_seconds_never_below_the_gemini_minimum(
    budget_s: float, deadline_ms: int
) -> None:
    assert http_deadline_ms(budget_s) == deadline_ms
    config = build_generate_config(tier_config(timeout_s=budget_s))
    assert config.http_options is not None
    assert config.http_options.timeout == deadline_ms
    assert deadline_ms >= GEMINI_MIN_DEADLINE_S * 1000


def test_every_text_harm_category_uses_block_only_high() -> None:
    config = build_generate_config(tier_config())

    assert config.safety_settings is not None
    categories = {setting.category for setting in config.safety_settings}
    assert types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT in categories
    assert len(categories) == 4
    assert {setting.threshold for setting in config.safety_settings} == {
        types.HarmBlockThreshold.BLOCK_ONLY_HIGH
    }


def test_config_without_schema_or_thinking_is_plain() -> None:
    config = build_generate_config(tier_config(thinking_level=None))

    assert config.response_mime_type is None
    assert config.response_json_schema is None
    assert config.thinking_config is None


def test_stable_prefix_is_engine_prompt_then_graph_instructions() -> None:
    request = sentiment_request(context=[TextPart("my node is down")])

    assert compose_system_instruction(request) == (
        "ENGINE RULES\n\nClassify the customer's sentiment."
    )


def test_context_parts_become_text_and_inline_image_parts() -> None:
    parts = build_parts([TextPart("look at this"), ImagePart(b"\x89PNG", "image/png")])

    assert parts[0].text == "look at this"
    assert parts[1].inline_data is not None
    assert parts[1].inline_data.mime_type == "image/png"
    assert parts[1].inline_data.data == b"\x89PNG"


def test_empty_answer_repair_has_no_fabricated_model_turn() -> None:
    invalid = InvalidOutput(
        detail="empty response", text="", usage=Usage(), model_id="m", finish_reason="STOP"
    )

    (only,) = repair_turns(invalid)

    assert only.role == "user"


def test_repair_turns_replay_the_answer_then_ask_for_a_fix() -> None:
    invalid = InvalidOutput(
        detail="confidence: too big",
        text='{"confidence": 3}',
        usage=Usage(),
        model_id="m",
        finish_reason="STOP",
    )

    model_turn, user_turn = repair_turns(invalid)

    assert model_turn.role == "model"
    assert model_turn.parts is not None
    assert model_turn.parts[0].text == '{"confidence": 3}'
    assert user_turn.role == "user"
    assert user_turn.parts is not None
    assert user_turn.parts[0].text is not None
    assert "confidence: too big" in user_turn.parts[0].text


def test_function_declaration_uses_json_schema_parameters() -> None:
    declaration = function_declaration(
        name="lookup", description="d", parameters_json_schema={"type": "object"}
    )

    assert declaration.name == "lookup"
    assert declaration.parameters_json_schema == {"type": "object"}


def test_audit_request_shape_holds_no_prompt_text_or_image_bytes() -> None:
    request = sentiment_request(
        context=[TextPart("my number is 5550123456"), ImagePart(b"secret", "image/jpeg")]
    )

    shape = redacted_request_shape(request)

    assert "5550123456" not in str(shape)
    assert "secret" not in str(shape)
    assert shape["output_schema"] == "Sentiment"
    assert shape["parts"] == [
        {"kind": "text", "chars": 23},
        {"kind": "image", "mime_type": "image/jpeg", "bytes": 6},
    ]


def test_audit_record_for_success_and_failure() -> None:
    request = sentiment_request(context=[TextPart("hi")])
    success = ModelSuccess(
        value=Sentiment(label="neutral", confidence=0.5),
        usage=Usage(input_tokens=3, output_tokens=2, cached_tokens=1),
        model_id="gemini-test-flash-001",
        finish_reason="STOP",
        repaired=True,
    )
    failure = ModelFailure(kind=ModelFailureKind.TRUNCATED, detail="cut")

    ok = structured_call_record(
        req=request, tier=tier_config(), result=success, latency_ms=12, attempts=2
    )
    bad = structured_call_record(
        req=request, tier=tier_config(), result=failure, latency_ms=5, attempts=1
    )

    assert isinstance(ok, ModelCallRecord)
    assert ok.stop_reason == "STOP"
    assert ok.model_id == "gemini-test-flash-001"
    assert ok.response["repaired"] is True
    assert ok.response["output_fields"] == ["confidence", "label"]
    assert "neutral" not in str(ok.response)
    assert ok.response["attempts"] == 2
    assert ok.usage.cached_tokens == 1
    assert bad.stop_reason == "TRUNCATED"
    assert bad.model_id == "gemini-test-flash"


def api_error(code: int) -> genai_errors.APIError:
    body = {"error": {"code": code, "message": "echo of user@example.com", "status": "X"}}
    if code >= 500:
        return genai_errors.ServerError(code, body)
    return genai_errors.ClientError(code, body)


@pytest.mark.parametrize("code", [408, 429, 500, 503])
def test_transient_api_errors_are_unavailable_with_status_only(code: int) -> None:
    failure = api_error_failure(api_error(code), model_id="m")

    assert failure.kind is ModelFailureKind.UNAVAILABLE
    assert failure.detail == f"Gemini API error {code}"


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_permanent_api_errors_are_rejected(code: int) -> None:
    failure = api_error_failure(api_error(code), model_id="m")

    assert failure.kind is ModelFailureKind.REJECTED
    assert "example.com" not in failure.detail


def test_transport_errors_are_unavailable_and_http_timeouts_are_timeouts() -> None:
    refused = api_error_failure(httpx.ConnectError("refused"), model_id="m")
    slow = api_error_failure(httpx.ReadTimeout("slow"), model_id="m")

    assert refused.kind is ModelFailureKind.UNAVAILABLE
    assert refused.detail == "Gemini transport error ConnectError"
    assert slow.kind is ModelFailureKind.TIMEOUT


def test_aiohttp_is_absent_so_api_errors_cover_every_transport_fault() -> None:
    # google-genai switches to aiohttp when importable; API_ERRORS would then miss its errors.
    assert importlib.util.find_spec("aiohttp") is None


def test_caller_timeout_only_lowers_the_tier_timeout() -> None:
    tier = tier_config(timeout_s=8.0)

    assert effective_tier(tier, None) is tier
    assert effective_tier(tier, 20.0) is tier
    assert effective_tier(tier, 1.5).timeout_s == 1.5


async def test_structured_without_api_key_fails_only_when_called(
    frozen_clock: FrozenClock,
) -> None:
    client = GenAIModelClient(
        api_key=None,
        tiers={Tier.UNDERSTANDING: tier_config()},
        recorder=NoOpModelCallRecorder(),
        clock=frozen_clock,
    )

    with pytest.raises(ModelNotConfigured, match="GOOGLE_API_KEY"):
        await client.structured(sentiment_request(context=[TextPart("hi")]))


def test_client_declares_structured_and_image_capabilities() -> None:
    assert GenAIModelClient.capabilities.structured_output
    assert GenAIModelClient.capabilities.image_input


async def test_aclose_without_any_call_is_a_no_op(frozen_clock: FrozenClock) -> None:
    client = GenAIModelClient(
        api_key=SecretStr("k"),
        tiers={Tier.UNDERSTANDING: tier_config()},
        recorder=NoOpModelCallRecorder(),
        clock=frozen_clock,
    )

    await client.aclose()


class _SlowModels:
    async def generate_content(self, **_: object) -> None:
        await asyncio.sleep(30)


class _SlowAio:
    models = _SlowModels()

    async def aclose(self) -> None:
        return None


class _SlowGemini:
    aio = _SlowAio()


async def test_our_timeout_enforces_a_budget_shorter_than_the_http_deadline(
    frozen_clock: FrozenClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(genai_client, "new_gemini_client", lambda _key: _SlowGemini())
    client = GenAIModelClient(
        api_key=SecretStr("test-key"),
        tiers={Tier.UNDERSTANDING: tier_config(timeout_s=8.0)},
        recorder=NoOpModelCallRecorder(),
        clock=frozen_clock,
    )
    request = dataclasses.replace(sentiment_request(context=[TextPart("hi")]), timeout_s=0.05)

    result = await client.structured(request)

    assert isinstance(result, ModelFailure)
    assert result.kind is ModelFailureKind.TIMEOUT
    await client.aclose()


def test_only_function_forces_function_calling_mode_any_for_that_function() -> None:
    """The reading must answer through `submit_result`, so Gemini follows its
    declared schema (enums included); other configs stay in the default mode."""
    forced = build_generate_config(tier_config(), only_function="submit_result")

    assert forced.tool_config is not None
    calling = forced.tool_config.function_calling_config
    assert calling is not None
    assert calling.mode == types.FunctionCallingConfigMode.ANY
    assert calling.allowed_function_names == ["submit_result"]
    assert build_generate_config(tier_config()).tool_config is None
