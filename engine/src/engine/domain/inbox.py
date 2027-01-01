"""External events received by event intake (`event_inbox`).

Every accepted webhook is stored once per `(tenant, source, event_id)`. An
event whose correlation key has no registered traversal yet is held `UNMATCHED` until a
matching correlation is registered or its TTL passes; expired events stay
listed for operators, never silently dropped.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.expr.unknown import Value


class EventKind(StrEnum):
    AUTHORITATIVE = "AUTHORITATIVE"
    """The source of truth for what the wait node awaits: follows its `next` edge."""
    HINT = "HINT"
    """A non-authoritative notice: follows the wait node's `hint.<source>` edge only."""


class InboxStatus(StrEnum):
    RECEIVED = "RECEIVED"
    MATCHED = "MATCHED"
    UNMATCHED = "UNMATCHED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True, slots=True, kw_only=True)
class InboxEvent:
    inbox_id: UUID
    tenant_id: str
    source: str
    event_id: str
    """The provider's id: the dedupe key within `(tenant, source)`."""
    kind: EventKind
    correlation_key: str | None
    status: InboxStatus
    payload: Mapping[str, Value] = field(default_factory=dict)
    """The validated, normalized body (what the signal carries to the graph)."""
    received_at: datetime
    expires_at: datetime
    traversal_id: UUID | None = None
    matched_at: datetime | None = None
