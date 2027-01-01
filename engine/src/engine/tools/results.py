"""What a tool call returns (`ToolResult`) and the evidence it leaves behind.

`ToolResult = Success | Failure`, a value: no business or integration failure crosses the
gateway as an exception. Each result carries its `Evidence` (request and provider bodies,
attempts, timing); the gateway hands it to an `EvidenceSink` and returns it as a value.
Reads are persisted by `engine.tools.evidence_store.ToolCallEvidenceSink` (one settled
`tool_call` row); writes by the ACT protocol (`engine.tools.act_protocol`). `ActOutcome` and
`Correlated` are what node executors get back from a write and a correlation registration.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from engine.domain.case import CaseId
from engine.domain.conversation import ContactInfo, ConversationId
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.expr.unknown import Value
from engine.tools.errors import ToolErrorCategory


@dataclass(frozen=True, slots=True, kw_only=True)
class CallScope:
    """Who is calling and by when: the visit (for audit links and trace IDs), the deadline
    the node grants (retries stop there), and the ACT idempotency key for writes."""

    traversal_id: TraversalId | None = None
    case_id: CaseId | None = None
    turn_id: TurnId | None = None
    node_id: str | None = None
    visit_seq: int | None = None
    deadline: datetime | None = None
    idempotency_key: str | None = None
    tool_call_id: UUID | None = None
    """The `tool_call` row this call is recorded as (set by `ScopedTools` / the ACT protocol)."""
    conversation_id: ConversationId | None = None
    contact: ContactInfo | None = field(default=None, repr=False)
    caller_address: str | None = field(default=None, repr=False)
    turn_session_id: str | None = None
    """Handed to the operation in `OperationContext`."""
    allow_prefetch_data: bool = False
    prefetch_max_age_s: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Evidence:
    """The audit trail of one call: what we sent and what came back."""

    tool: str
    package: str
    request: object
    """The validated request as JSON-safe data."""
    response: object
    """The provider's raw body on the last attempt (or the computed result)."""
    status_code: int | None
    attempts: int
    started_at: datetime
    finished_at: datetime
    category: ToolErrorCategory | None = None
    """None when the call succeeded."""
    business_reason: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Provenance:
    """Where a fact came from: tool, connector, and observation time."""

    tool: str
    package: str
    observed_at: datetime
    from_prefetch: bool = False
    from_turn: bool = False
    """Answered by an earlier call of the same turn, not by a new one."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Success:
    data: Value
    """The validated response as an expression value (absent fields read as `UNKNOWN`)."""
    provenance: Provenance
    evidence: Evidence
    tool_call_id: UUID | None = None
    """The `tool_call` row holding this call's evidence (facts cite it)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Failure:
    category: ToolErrorCategory
    business_reason: str | None
    """Stable code a graph routes on as `business_error.<reason>`; None for faults."""
    retryable: bool
    message: str
    evidence: Evidence
    tool_call_id: UUID | None = None
    reply_message: str | None = field(default=None, repr=False)

    @property
    def is_unknown_outcome(self) -> bool:
        return self.category is ToolErrorCategory.UNKNOWN_OUTCOME


type ToolResult = Success | Failure


class ActStatus(StrEnum):
    """How a write ended, after reconciliation (the `ACT` node's edge)."""

    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True, kw_only=True)
class ActOutcome:
    """The settled outcome of one write through the ACT protocol."""

    status: ActStatus
    tool_call_id: UUID | None
    data: Value = None
    """The validated result of a `CONFIRMED` write (also when replayed from the row)."""
    category: ToolErrorCategory | None = None
    business_reason: str | None = None
    message: str = ""
    replayed: bool = False
    """True when a duplicate idempotency key returned the stored outcome without calling."""
    observed_at: datetime | None = None
    reply_message: str | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class Correlated:
    """A correlation registration: `created` False when the key was already registered;
    `conflict` True when it belongs to another traversal (callbacks will not reach this one)."""

    created: bool
    conflict: bool = False


class EvidenceSink(Protocol):
    async def record(self, evidence: Evidence, scope: CallScope) -> None:
        """Keep the evidence of one call (on the `tool_call` row, redacted)."""
        ...


class NoOpEvidenceSink:
    async def record(self, evidence: Evidence, scope: CallScope) -> None:
        return None
