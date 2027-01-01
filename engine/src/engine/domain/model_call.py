"""Model-call audit rows (`model_call`).

One row per paid model call (one per agent run), linked to the traversal and visit that made
it, or to the conversation and turn for binding-agent calls. `request` is redacted to its
shape; `response` keeps the outcome and output field names, never values (they may hold PII).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.values import JsonValue


class ModelPurpose(StrEnum):
    """Why a model was called; the `model_call.purpose` values (one definition)."""

    UNDERSTANDING = "UNDERSTANDING"
    EXTRACT = "EXTRACT"
    AGENT = "AGENT"
    PHRASING = "PHRASING"
    TRANSLATION = "TRANSLATION"
    """Wording in another language. Builder translation drafts are logged, never
    stored (no traversal or conversation owns them); the speaking step at delivery
    belongs to a conversation and is stored like any other call."""
    VALUES = "VALUES"
    """The value reading: which input a value in a message is for."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ModelCall:
    """One `model_call` row. At least one owner (`traversal_id` or `conversation_id`)."""

    model_call_id: UUID
    tenant_id: str
    purpose: ModelPurpose
    tier: str
    model: str
    prompt_ref: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    latency_ms: int
    stop_reason: str
    request: Mapping[str, JsonValue]
    response: Mapping[str, JsonValue]
    created_at: datetime
    traversal_id: UUID | None = None
    visit_seq: int | None = None
    conversation_id: UUID | None = None
    turn_id: UUID | None = None

    def __post_init__(self) -> None:
        if self.traversal_id is None and self.conversation_id is None:
            raise ValueError("a model call needs a traversal_id or a conversation_id")
        tokens = (
            self.input_tokens,
            self.output_tokens,
            self.cache_read_tokens,
            self.cache_write_tokens,
        )
        if min(tokens) < 0:
            raise ValueError("token counts cannot be negative")
