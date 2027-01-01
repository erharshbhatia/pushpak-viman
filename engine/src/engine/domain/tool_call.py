"""Tool calls: the audit row of every backend call and the intent log of writes (ACT protocol).

A write's row is recorded `PENDING` before the call and settled `CONFIRMED`,
`FAILED`, or `UNKNOWN` afterwards; an `UNKNOWN` (or a `PENDING` left by a crash) is reconciled,
never retried with a new key. Reads are recorded once, already settled, as evidence.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from engine.domain.traversal import TraversalId
from engine.domain.values import JsonValue


class ToolCallStatus(StrEnum):
    PENDING = "PENDING"
    """Intent recorded; the outcome is not known yet (a crash may have left it here)."""
    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    """The call certainly did not take effect (or the read failed)."""
    UNKNOWN = "UNKNOWN"
    """The call may or may not have taken effect; reconcile or hand off."""

    @property
    def is_settled(self) -> bool:
        """CONFIRMED and FAILED are final: a duplicate key returns them without calling."""
        return self in (ToolCallStatus.CONFIRMED, ToolCallStatus.FAILED)


class ToolOpClass(StrEnum):
    """The operation class recorded on the row (mirrors the connector SDK's `OpClass`)."""

    READ = "READ"
    WRITE_IDEMPOTENT = "WRITE_IDEMPOTENT"
    WRITE_RECONCILABLE = "WRITE_RECONCILABLE"
    WRITE_UNSAFE = "WRITE_UNSAFE"


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolCallOutcome:
    """How a call ended: what came back and when (applied by `mark_*`)."""

    completed_at: datetime
    response: JsonValue = None
    """The provider's body as evidence (PII redacted)."""
    result: JsonValue = None
    """The validated result data or optional failure reply text as a tagged expression value
    (`encode_value`), interpreted by call status when replaying the stored outcome."""
    error_category: str | None = None
    business_reason: str | None = None
    downstream_ref: str | None = None
    attempts: int = 1
    latency_ms: int | None = None
    reconciled: bool = False
    """True when a reconcile settled the call (sets `reconciled_at`)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolCallRecord:
    tool_call_id: UUID
    tenant_id: str
    traversal_id: TraversalId
    visit_seq: int
    node_id: str
    operation: str
    op_class: ToolOpClass
    idempotency_key: str | None
    """Writes only (namespaced by tenant in the unique index)."""
    status: ToolCallStatus
    request: JsonValue
    """The validated request as evidence (PII redacted)."""
    started_at: datetime
    response: JsonValue = None
    result: JsonValue = None
    error_category: str | None = None
    business_reason: str | None = None
    downstream_ref: str | None = None
    attempts: int = 0
    latency_ms: int | None = None
    completed_at: datetime | None = None
    reconciled_at: datetime | None = None

    def settled(self, status: ToolCallStatus, outcome: ToolCallOutcome) -> "ToolCallRecord":
        """This row after `outcome` (used by both repository implementations)."""
        return ToolCallRecord(
            tool_call_id=self.tool_call_id,
            tenant_id=self.tenant_id,
            traversal_id=self.traversal_id,
            visit_seq=self.visit_seq,
            node_id=self.node_id,
            operation=self.operation,
            op_class=self.op_class,
            idempotency_key=self.idempotency_key,
            status=status,
            request=self.request,
            started_at=self.started_at,
            response=outcome.response,
            result=outcome.result,
            error_category=outcome.error_category,
            business_reason=outcome.business_reason,
            downstream_ref=outcome.downstream_ref or self.downstream_ref,
            attempts=self.attempts + outcome.attempts,
            latency_ms=outcome.latency_ms,
            completed_at=outcome.completed_at,
            reconciled_at=outcome.completed_at if outcome.reconciled else self.reconciled_at,
        )
