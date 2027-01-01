"""Vendor-free rules for structured model output.

The Gemini adapter converts a vendor response into a `RawGeneration` (a direct field copy);
everything that decides what the response *means* lives here so it is unit-tested on
Gemini-shaped payloads without a model (OPEN-DECISIONS):

- finish reasons are checked before content: a blocked prompt or a safety finish is
  `SAFETY_BLOCKED`, `MAX_TOKENS` is `TRUNCATED`; partial data is never returned;
- the JSON text is re-validated with the Pydantic schema; invalid output gets one repair
  attempt (the adapter's job), then `INVALID_OUTPUT`.
"""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError

from engine.models.port import (
    ModelFailure,
    ModelFailureKind,
    ModelResult,
    ModelSuccess,
    StructuredRequest,
    Usage,
)

# Finish reasons that mean content was withheld by a policy filter.
SAFETY_FINISH_REASONS = frozenset(
    {
        "SAFETY",
        "BLOCKLIST",
        "PROHIBITED_CONTENT",
        "SPII",
        "RECITATION",
        "IMAGE_SAFETY",
        "IMAGE_PROHIBITED_CONTENT",
        "IMAGE_RECITATION",
    }
)
TRUNCATION_FINISH_REASONS = frozenset({"MAX_TOKENS"})
# A missing finish reason with text present is read as a normal stop.
NORMAL_FINISH_REASONS = frozenset({"STOP", "FINISH_REASON_UNSPECIFIED"})
MAX_REPORTED_ERRORS = 8


@dataclass(frozen=True, slots=True, kw_only=True)
class RawGeneration:
    """The parts of one vendor response that decide its meaning (copied, not interpreted)."""

    model_id: str
    prompt_block_reason: str | None
    finish_reason: str | None
    text: str | None
    usage: Usage


@dataclass(frozen=True, slots=True, kw_only=True)
class InvalidOutput:
    """Text came back but it does not validate; eligible for one repair attempt."""

    detail: str
    text: str
    usage: Usage
    model_id: str
    finish_reason: str


type Interpretation[T: BaseModel] = ModelSuccess[T] | ModelFailure | InvalidOutput


def json_schema_for(schema: type[BaseModel]) -> dict[str, Any]:
    """The JSON Schema sent as the response schema (Gemini accepts `$defs`/`$ref`)."""
    return schema.model_json_schema()


def interpret_generation[T: BaseModel](raw: RawGeneration, schema: type[T]) -> Interpretation[T]:
    """Decide what a response means: finish reason first, then schema validation."""
    finish = raw.finish_reason or ""
    if raw.prompt_block_reason:
        return _failure(
            ModelFailureKind.SAFETY_BLOCKED, f"prompt blocked: {raw.prompt_block_reason}", raw
        )
    if finish in SAFETY_FINISH_REASONS:
        return _failure(ModelFailureKind.SAFETY_BLOCKED, f"finish reason {finish}", raw)
    if finish in TRUNCATION_FINISH_REASONS:
        return _failure(ModelFailureKind.TRUNCATED, "output hit max_output_tokens", raw)
    if finish and finish not in NORMAL_FINISH_REASONS:
        return _failure(ModelFailureKind.INVALID_OUTPUT, f"finish reason {finish}", raw)
    if not raw.text or not raw.text.strip():
        return InvalidOutput(
            detail="empty response",
            text="",
            usage=raw.usage,
            model_id=raw.model_id,
            finish_reason=finish,
        )
    try:
        value = schema.model_validate_json(raw.text)
    except ValidationError as error:
        return InvalidOutput(
            detail=format_validation_errors(error),
            text=raw.text,
            usage=raw.usage,
            model_id=raw.model_id,
            finish_reason=finish,
        )
    return ModelSuccess(
        value=value, usage=raw.usage, model_id=raw.model_id, finish_reason=finish or "STOP"
    )


def without_repair(invalid: InvalidOutput) -> ModelFailure:
    """An invalid answer the caller has no budget to ask again for."""
    return ModelFailure(
        kind=ModelFailureKind.INVALID_OUTPUT,
        detail=invalid.detail,
        usage=invalid.usage,
        model_id=invalid.model_id,
        finish_reason=invalid.finish_reason,
    )


def after_repair[T: BaseModel](first: InvalidOutput, second: Interpretation[T]) -> ModelResult[T]:
    """Combine the repair attempt with the first try: usage is summed, a second invalid
    answer becomes `INVALID_OUTPUT`."""
    match second:
        case ModelSuccess():
            return ModelSuccess(
                value=second.value,
                usage=first.usage + second.usage,
                model_id=second.model_id,
                finish_reason=second.finish_reason,
                repaired=True,
            )
        case ModelFailure():
            return ModelFailure(
                kind=second.kind,
                detail=second.detail,
                usage=first.usage + second.usage,
                model_id=second.model_id,
                finish_reason=second.finish_reason,
            )
        case InvalidOutput():
            return ModelFailure(
                kind=ModelFailureKind.INVALID_OUTPUT,
                detail=f"invalid after repair: {second.detail}",
                usage=first.usage + second.usage,
                model_id=second.model_id,
                finish_reason=second.finish_reason,
            )


def format_validation_errors(error: ValidationError) -> str:
    """Location and message of each error, without the offending input (it may hold PII)."""
    lines = [
        f"{'.'.join(str(part) for part in item['loc']) or '<root>'}: {item['msg']}"
        for item in error.errors(include_input=False, include_url=False)[:MAX_REPORTED_ERRORS]
    ]
    return "; ".join(lines)


def compose_system_instruction[T: BaseModel](req: StructuredRequest[T]) -> str:
    """Stable prefix: engine system prompt, then the graph's instructions."""
    parts = [req.system_prompt, req.instructions]
    return "\n\n".join(part for part in parts if part)


def _failure(kind: ModelFailureKind, detail: str, raw: RawGeneration) -> ModelFailure:
    return ModelFailure(
        kind=kind,
        detail=detail,
        usage=raw.usage,
        model_id=raw.model_id,
        finish_reason=raw.finish_reason or "",
    )
