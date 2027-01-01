"""A case (`support_case`) is one objective: one thing the customer wants done.

Its runs (traversals) point at it; it may span conversations. Rows written before objectives existed
have no intent and may hold several runs of different workflows (one case per customer).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import NewType
from uuid import UUID

from engine.domain.values import JsonValue

CaseId = NewType("CaseId", UUID)


class CaseStatus(StrEnum):
    OPEN = "OPEN"
    WAITING = "WAITING"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


ACTIVE_CASE_STATUSES = frozenset({CaseStatus.OPEN, CaseStatus.WAITING})
"""An objective is open while `OPEN` or `WAITING`."""


class CaseOwner(StrEnum):
    AUTOMATION = "AUTOMATION"
    AGENT = "AGENT"


@dataclass(frozen=True, slots=True, kw_only=True)
class Case:
    case_id: CaseId
    tenant_id: str
    status: CaseStatus
    owner: CaseOwner
    priority: int
    version: int
    opened_at: datetime
    customer_ref: str | None = None
    """Opaque (e.g. `<scheme>:<id>`); None until the customer is identified."""
    closed_at: datetime | None = None
    intent: str | None = None
    """The catalog intent id the objective is for; None on rows written before objectives
    existed."""
    details: Mapping[str, JsonValue] = field(default_factory=dict)
    """What the customer said about the objective, as said, keyed by the names the intent
    accepts; opaque to the engine."""
