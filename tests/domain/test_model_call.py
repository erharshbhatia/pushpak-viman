"""`ModelCall` invariants (`ck_model_call_owner`, `ck_model_call_tokens`)."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import pytest

from engine.domain.model_call import ModelCall, ModelPurpose

CALL = ModelCall(
    model_call_id=UUID(int=1),
    tenant_id="t1",
    traversal_id=UUID(int=2),
    visit_seq=1,
    purpose=ModelPurpose.EXTRACT,
    tier="understanding",
    model="gemini-test-model",
    prompt_ref="g@1:p",
    input_tokens=1,
    output_tokens=1,
    cache_read_tokens=0,
    cache_write_tokens=0,
    latency_ms=10,
    stop_reason="STOP",
    request={},
    response={},
    created_at=datetime(2026, 9, 27, tzinfo=UTC),
)


def test_a_call_owned_by_a_conversation_alone_is_valid() -> None:
    call = replace(CALL, traversal_id=None, visit_seq=None, conversation_id=UUID(int=3))
    assert call.conversation_id == UUID(int=3)


def test_a_call_needs_an_owner() -> None:
    with pytest.raises(ValueError, match="traversal_id or a conversation_id"):
        replace(CALL, traversal_id=None)


def test_token_counts_cannot_be_negative() -> None:
    with pytest.raises(ValueError, match="negative"):
        replace(CALL, cache_read_tokens=-1)
