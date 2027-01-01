"""Model-call audit records built by the adapters.

Requests are redacted to their shape (part kinds and sizes, schema name, prompt ref); responses
keep the outcome and which output fields were produced, never prompt text, image bytes, or
output values (they may hold PII).
"""

from collections.abc import Sequence

from pydantic import BaseModel, JsonValue

from engine.models.audit import ModelCallRecord
from engine.models.port import (
    AgentFailure,
    AgentRequest,
    AgentSuccess,
    ImagePart,
    ModelFailure,
    ModelResult,
    ModelSuccess,
    StructuredRequest,
    TextPart,
)
from engine.models.tiers import TierConfig


def redacted_request_shape[T: BaseModel](req: StructuredRequest[T]) -> dict[str, JsonValue]:
    """What the audit may keep about a request: its shape, never its text or image bytes."""
    parts: list[JsonValue] = []
    for part in req.context:
        match part:
            case TextPart(text=text):
                parts.append({"kind": "text", "chars": len(text)})
            case ImagePart(data=data, mime_type=mime_type):
                parts.append({"kind": "image", "mime_type": mime_type, "bytes": len(data)})
    return {
        "prompt_ref": req.scope.prompt_ref,
        "output_schema": req.output_schema.__name__,
        "instructions_chars": len(req.instructions),
        "parts": parts,
    }


def structured_call_record[T: BaseModel](
    *,
    req: StructuredRequest[T],
    tier: TierConfig,
    result: ModelResult[T],
    latency_ms: int,
    attempts: int,
) -> ModelCallRecord:
    response: dict[str, JsonValue]
    match result:
        case ModelSuccess():
            response = {"output_fields": output_fields(result.value), "repaired": result.repaired}
            stop_reason, usage, model_id = result.finish_reason, result.usage, result.model_id
        case ModelFailure():
            response = {"failure": result.kind.value, "detail": result.detail}
            stop_reason, usage, model_id = result.kind.value, result.usage, result.model_id
    response["attempts"] = attempts
    return ModelCallRecord(
        scope=req.scope,
        tier=tier.tier,
        model_id=model_id or tier.model_id,
        usage=usage,
        latency_ms=latency_ms,
        stop_reason=stop_reason,
        request=redacted_request_shape(req),
        response=response,
    )


def output_fields(value: BaseModel) -> list[JsonValue]:
    """The audit keeps which fields were produced, not their values (they may hold PII; the
    values themselves are stored with the visit or turn that uses them)."""
    return list[JsonValue](sorted(value.model_dump(exclude_none=True)))


def agent_run_record[T: BaseModel](
    *,
    req: AgentRequest[T],
    tier: TierConfig,
    tool_names: Sequence[str],
    result: AgentSuccess[T] | AgentFailure,
    model_calls: int,
    latency_ms: int,
) -> ModelCallRecord:
    """One audit record per agent run (tokens summed over its model round trips)."""
    response: dict[str, JsonValue] = {
        "tool_calls": [
            {
                "seq": c.seq,
                "name": c.name,
                "ok": c.ok,
                "evidence_ref": c.evidence_ref,
                "error_code": c.error_code,
            }
            for c in result.tool_calls
        ],
        "model_calls": model_calls,
    }
    if isinstance(result, AgentSuccess):
        response["output_fields"] = output_fields(result.value)
        response["used_fallback"] = result.used_fallback
        stop_reason = "SUBMITTED" if not result.used_fallback else "FALLBACK"
    else:
        response["failure"] = result.kind.value
        response["detail"] = result.detail
        stop_reason = result.kind.value
    return ModelCallRecord(
        scope=req.scope,
        tier=tier.tier,
        model_id=result.model_id or tier.model_id,
        usage=result.usage,
        latency_ms=latency_ms,
        stop_reason=stop_reason,
        request={
            "prompt_ref": req.scope.prompt_ref,
            "output_schema": req.output_schema.__name__,
            "input_chars": len(req.input),
            "tools": list(tool_names),
            "budget": {
                "max_tool_calls": req.budget.max_tool_calls,
                "max_model_calls": req.budget.max_model_calls,
                "timeout_s": req.budget.timeout_s,
                **(
                    {"max_tokens": req.budget.max_tokens}
                    if req.budget.max_tokens is not None
                    else {}
                ),
            },
        },
        response=response,
    )
