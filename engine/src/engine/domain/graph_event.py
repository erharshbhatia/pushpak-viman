"""Audit trail of stored graphs (`graph_event`, append-only)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.values import JsonValue


class GraphEventKind(StrEnum):
    DRAFT_CREATED = "DRAFT_CREATED"
    DRAFT_SAVED = "DRAFT_SAVED"
    DRAFT_DELETED = "DRAFT_DELETED"
    CHECK_REQUESTED = "CHECK_REQUESTED"
    CHECK_FINISHED = "CHECK_FINISHED"
    PUBLISHED = "PUBLISHED"
    ACTIVATED = "ACTIVATED"
    DEACTIVATED = "DEACTIVATED"
    """The active pointer was removed: the graph was taken offline."""
    RETIRED = "RETIRED"
    IMPORTED = "IMPORTED"


@dataclass(frozen=True, slots=True, kw_only=True)
class GraphEvent:
    event_id: UUID
    tenant_id: str
    graph_id: str
    kind: GraphEventKind
    actor: str
    at: datetime
    version: int | None = None
    """The published version the event is about, when there is one."""
    details: Mapping[str, JsonValue] = field(default_factory=dict)
