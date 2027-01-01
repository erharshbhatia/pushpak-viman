"""What a traversal is waiting for (`traversal_wait`, at most one row per traversal)."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class WaitKind(StrEnum):
    EVENT = "EVENT"
    TIMER = "TIMER"
    HUMAN = "HUMAN"


@dataclass(frozen=True, slots=True, kw_only=True)
class TraversalWait:
    traversal_id: UUID
    tenant_id: str
    node_id: str
    kind: WaitKind
    opened_at: datetime
    event_source: str | None = None
    event_key: str | None = None
    """The evaluated `WAIT_EVENT.key`: with it, only events for this key match."""
    hint_sources: tuple[str, ...] = field(default_factory=tuple)
    deadline_at: datetime | None = None
