"""Conversation-scoped enterprise data received by the customer context provider."""

from dataclasses import dataclass
from datetime import datetime

from engine.domain.values import JsonValue


@dataclass(frozen=True, slots=True)
class PrefetchSnapshot:
    fetched_at: datetime
    expires_at: datetime
    sections: dict[str, JsonValue]
