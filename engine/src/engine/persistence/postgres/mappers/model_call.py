"""`model_call` rows ↔ `ModelCall`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.model_call import ModelCall, ModelPurpose


def model_call_to_row(call: ModelCall) -> dict[str, Any]:
    return {
        "model_call_id": call.model_call_id,
        "tenant_id": call.tenant_id,
        "traversal_id": call.traversal_id,
        "visit_seq": call.visit_seq,
        "conversation_id": call.conversation_id,
        "turn_id": call.turn_id,
        "purpose": call.purpose.value,
        "tier": call.tier,
        "model": call.model,
        "prompt_ref": call.prompt_ref,
        "input_tokens": call.input_tokens,
        "output_tokens": call.output_tokens,
        "cache_read_tokens": call.cache_read_tokens,
        "cache_write_tokens": call.cache_write_tokens,
        "latency_ms": call.latency_ms,
        "stop_reason": call.stop_reason,
        "request": dict(call.request),
        "response": dict(call.response),
        "created_at": call.created_at,
    }


def model_call_from_row(row: RowMapping) -> ModelCall:
    return ModelCall(
        model_call_id=row["model_call_id"],
        tenant_id=row["tenant_id"],
        traversal_id=row["traversal_id"],
        visit_seq=row["visit_seq"],
        conversation_id=row["conversation_id"],
        turn_id=row["turn_id"],
        purpose=ModelPurpose(row["purpose"]),
        tier=row["tier"],
        model=row["model"],
        prompt_ref=row["prompt_ref"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        cache_read_tokens=row["cache_read_tokens"],
        cache_write_tokens=row["cache_write_tokens"],
        latency_ms=row["latency_ms"],
        stop_reason=row["stop_reason"],
        request=row["request"],
        response=row["response"],
        created_at=row["created_at"],
    )
