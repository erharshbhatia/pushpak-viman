"""Human tasks: a case handed to a person by a `HANDOFF` node (`human_task`).

At most one task per traversal is active (`OPEN` or `CLAIMED`). Release records the agent's
outcome and signals the traversal (`AGENT_RELEASE`); an SLA breach or the end of the wait
cancels a task nobody released. The handoff package is stored whole (it may contain PII and is
never logged).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import NewType
from uuid import UUID

from engine.domain.values import JsonValue

HumanTaskId = NewType("HumanTaskId", UUID)


class HumanTaskStatus(StrEnum):
    OPEN = "OPEN"
    CLAIMED = "CLAIMED"
    RELEASED = "RELEASED"
    CANCELLED = "CANCELLED"

    @property
    def is_active(self) -> bool:
        return self in (HumanTaskStatus.OPEN, HumanTaskStatus.CLAIMED)


@dataclass(frozen=True, slots=True, kw_only=True)
class HumanTaskDraft:
    """What a `HANDOFF` node asks the walker to create with its checkpoint (the executor never
    writes; the walker adds tenant, case, traversal, and conversation)."""

    task_id: HumanTaskId
    queue: str
    reason_codes: tuple[str, ...]
    package: Mapping[str, JsonValue]
    sla_due_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class HumanTask:
    task_id: HumanTaskId
    tenant_id: str
    case_id: UUID
    traversal_id: UUID
    queue: str
    status: HumanTaskStatus
    reason_codes: tuple[str, ...]
    package: Mapping[str, JsonValue]
    sla_due_at: datetime
    version: int
    created_at: datetime
    conversation_id: UUID | None = None
    assignee: str | None = None
    outcome: Mapping[str, JsonValue] | None = None
    claimed_at: datetime | None = None
    released_at: datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class HumanTaskNote:
    """One entry of a task's thread: an agent note or a customer turn relayed while the
    agent owns the conversation (author `customer`)."""

    note_id: UUID
    tenant_id: str
    task_id: HumanTaskId
    author: str
    body: str
    created_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ReleaseOutcome:
    """What the agent decided when handing the case back (the `AGENT_RELEASE` payload)."""

    code: str
    notes: str | None = None
    released_by: str = "agent"
    details: Mapping[str, JsonValue] = field(default_factory=dict)

    def as_json(self) -> dict[str, JsonValue]:
        return {
            "code": self.code,
            "notes": self.notes,
            "released_by": self.released_by,
            "details": dict(self.details),
        }
