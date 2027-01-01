"""`ToolCallEvidenceSink`: persists a read's evidence as one settled `tool_call` row.

The gateway hands every call's `Evidence` to its sink. Reads made for a traversal visit
(`CallScope` with traversal, visit, node, and no idempotency key) are stored here, redacted,
in their own unit of work, so the audit trail survives even if the visit later fails. Writes
carry an idempotency key: the ACT protocol records them itself (intent first).
"""

from collections.abc import Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum

from engine.domain.ids import IdGenerator
from engine.domain.tool_call import ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.values import JsonValue
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.tools.redaction import PiiRedactor
from engine.tools.results import CallScope, Evidence

log = get_logger(__name__)


class ToolCallEvidenceSink:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        *,
        ids: IdGenerator,
        tenant_id: str,
        redactor: PiiRedactor | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._ids = ids
        self._tenant_id = tenant_id
        self._redactor = redactor or PiiRedactor()

    async def record(self, evidence: Evidence, scope: CallScope) -> None:
        if scope.idempotency_key is not None:
            return
        if scope.traversal_id is None or scope.visit_seq is None or scope.node_id is None:
            return
        record = ToolCallRecord(
            tool_call_id=scope.tool_call_id or self._ids.new(),
            tenant_id=self._tenant_id,
            traversal_id=scope.traversal_id,
            visit_seq=scope.visit_seq,
            node_id=scope.node_id,
            operation=evidence.tool,
            op_class=ToolOpClass.READ,
            idempotency_key=None,
            status=ToolCallStatus.CONFIRMED if evidence.category is None else ToolCallStatus.FAILED,
            request=self._redactor.redact(as_json(evidence.request)),
            started_at=evidence.started_at,
            response=self._redactor.redact(as_json(evidence.response)),
            error_category=None if evidence.category is None else evidence.category.value,
            business_reason=evidence.business_reason,
            attempts=evidence.attempts,
            latency_ms=latency_ms(evidence),
            completed_at=evidence.finished_at,
        )
        async with self._uow_factory() as uow:
            await uow.tool_calls.record(record)
            await uow.commit()
        log.debug(
            "tool.evidence_recorded", tool=evidence.tool, tool_call_id=str(record.tool_call_id)
        )


def latency_ms(evidence: Evidence) -> int:
    return max(0, int((evidence.finished_at - evidence.started_at) / timedelta(milliseconds=1)))


def as_json(data: object) -> JsonValue:
    """Evidence as plain JSON: decimals and instants as strings, models' dumps kept as is."""
    if data is None or isinstance(data, bool | int | float | str):
        return data
    if isinstance(data, Decimal):
        return str(data)
    if isinstance(data, datetime | date):
        return data.isoformat()
    if isinstance(data, timedelta):
        return data.total_seconds()
    if isinstance(data, Enum):
        return as_json(data.value)
    if isinstance(data, Mapping):
        return {str(key): as_json(item) for key, item in data.items()}
    if isinstance(data, list | tuple):
        return [as_json(item) for item in data]
    return str(data)
