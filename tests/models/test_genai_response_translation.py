"""Gemini response → typed result, on Gemini-shaped payloads (OPEN-DECISIONS: failure paths are
tested on the adapter's pure translation functions; no model is faked)."""

from typing import Any

import pytest
from google.genai import types
from pydantic import BaseModel, ValidationError

from engine.models.genai_client import enum_name, to_raw_generation, usage_from_metadata
from engine.models.port import ModelFailure, ModelFailureKind, ModelSuccess, Usage
from engine.models.structured_output import (
    InvalidOutput,
    RawGeneration,
    after_repair,
    format_validation_errors,
    interpret_generation,
)
from tests.models.helpers import Sentiment

USAGE = {
    "promptTokenCount": 120,
    "candidatesTokenCount": 20,
    "cachedContentTokenCount": 100,
    "thoughtsTokenCount": 7,
    "totalTokenCount": 147,
}


def gemini_response(
    *,
    finish_reason: str | None = "STOP",
    parts: list[dict[str, Any]] | None = None,
    block_reason: str | None = None,
    with_candidate: bool = True,
) -> types.GenerateContentResponse:
    payload: dict[str, Any] = {"usageMetadata": USAGE, "modelVersion": "gemini-test-flash-001"}
    if with_candidate:
        candidate: dict[str, Any] = {"content": {"role": "model", "parts": parts or []}}
        if finish_reason is not None:
            candidate["finishReason"] = finish_reason
        payload["candidates"] = [candidate]
    if block_reason is not None:
        payload["promptFeedback"] = {"blockReason": block_reason}
    return types.GenerateContentResponse.model_validate(payload)


def interpret(response: types.GenerateContentResponse) -> object:
    return interpret_generation(to_raw_generation(response, model_id="fallback-id"), Sentiment)


def test_stop_with_schema_valid_json_is_success_with_usage() -> None:
    result = interpret(gemini_response(parts=[{"text": '{"label": "neutral", "confidence": 0.8}'}]))

    assert isinstance(result, ModelSuccess)
    assert result.value == Sentiment(label="neutral", confidence=0.8)
    assert result.usage == Usage(
        input_tokens=120, output_tokens=20, cached_tokens=100, thinking_tokens=7
    )
    assert result.model_id == "gemini-test-flash-001"
    assert result.finish_reason == "STOP"


def test_blocked_prompt_is_safety_blocked() -> None:
    result = interpret(gemini_response(with_candidate=False, block_reason="SAFETY"))

    assert isinstance(result, ModelFailure)
    assert result.kind is ModelFailureKind.SAFETY_BLOCKED
    assert "SAFETY" in result.detail


@pytest.mark.parametrize("reason", ["SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"])
def test_safety_finish_is_checked_before_content(reason: str) -> None:
    valid_json = '{"label": "neutral", "confidence": 0.8}'

    result = interpret(gemini_response(finish_reason=reason, parts=[{"text": valid_json}]))

    assert isinstance(result, ModelFailure)
    assert result.kind is ModelFailureKind.SAFETY_BLOCKED


def test_max_tokens_is_truncated_and_never_partial_data() -> None:
    result = interpret(
        gemini_response(finish_reason="MAX_TOKENS", parts=[{"text": '{"label": "neu'}])
    )

    assert isinstance(result, ModelFailure)
    assert result.kind is ModelFailureKind.TRUNCATED
    assert result.usage.input_tokens == 120


@pytest.mark.parametrize("reason", ["OTHER", "LANGUAGE", "MALFORMED_FUNCTION_CALL"])
def test_other_abnormal_finishes_are_invalid_output_without_repair(reason: str) -> None:
    result = interpret(gemini_response(finish_reason=reason, parts=[{"text": "{}"}]))

    assert isinstance(result, ModelFailure)
    assert result.kind is ModelFailureKind.INVALID_OUTPUT


def test_invalid_json_is_eligible_for_repair() -> None:
    result = interpret(gemini_response(parts=[{"text": "label: neutral"}]))

    assert isinstance(result, InvalidOutput)
    assert result.text == "label: neutral"
    assert result.detail


def test_schema_violation_is_eligible_for_repair_and_names_the_field() -> None:
    result = interpret(gemini_response(parts=[{"text": '{"label": "neutral", "confidence": 3}'}]))

    assert isinstance(result, InvalidOutput)
    assert "confidence" in result.detail


def test_empty_candidate_is_eligible_for_repair() -> None:
    assert isinstance(interpret(gemini_response(parts=[])), InvalidOutput)


def test_thought_parts_are_never_read_as_output() -> None:
    parts: list[dict[str, Any]] = [
        {"text": "thinking about it", "thought": True},
        {"text": '{"label": "positive", "confidence": 0.9}'},
    ]

    result = interpret(gemini_response(parts=parts))

    assert isinstance(result, ModelSuccess)
    assert result.value.label == "positive"


def test_enum_names_are_normalized_and_unknown_strings_kept() -> None:
    assert enum_name(types.FinishReason.MAX_TOKENS) == "MAX_TOKENS"
    assert enum_name("SOMETHING_NEW") == "SOMETHING_NEW"
    assert enum_name(None) is None


def raw(text: str, finish: str = "STOP") -> RawGeneration:
    return RawGeneration(
        model_id="m",
        prompt_block_reason=None,
        finish_reason=finish,
        text=text,
        usage=Usage(input_tokens=10, output_tokens=5),
    )


def test_repair_success_sums_usage_and_marks_repaired() -> None:
    first = interpret_generation(raw("nope"), Sentiment)
    assert isinstance(first, InvalidOutput)
    second = interpret_generation(raw('{"label": "negative", "confidence": 0.7}'), Sentiment)

    result = after_repair(first, second)

    assert isinstance(result, ModelSuccess)
    assert result.repaired is True
    assert result.usage == Usage(input_tokens=20, output_tokens=10)


def test_invalid_after_repair_is_invalid_output() -> None:
    first = interpret_generation(raw("nope"), Sentiment)
    assert isinstance(first, InvalidOutput)

    result = after_repair(first, interpret_generation(raw("still nope"), Sentiment))

    assert isinstance(result, ModelFailure)
    assert result.kind is ModelFailureKind.INVALID_OUTPUT
    assert result.usage == Usage(input_tokens=20, output_tokens=10)


def test_repair_attempt_that_is_truncated_stays_truncated() -> None:
    first = interpret_generation(raw("nope"), Sentiment)
    assert isinstance(first, InvalidOutput)

    result = after_repair(first, interpret_generation(raw("{", finish="MAX_TOKENS"), Sentiment))

    assert isinstance(result, ModelFailure)
    assert result.kind is ModelFailureKind.TRUNCATED


def test_validation_error_text_omits_the_input_value() -> None:
    class Contact(BaseModel):
        number: int

    with pytest.raises(ValidationError) as caught:
        Contact.model_validate({"number": "call me at nine-eight-seven"})

    text = format_validation_errors(caught.value)
    assert "number" in text
    assert "nine-eight-seven" not in text


def test_missing_usage_metadata_is_zero() -> None:
    assert usage_from_metadata(None) == Usage()
