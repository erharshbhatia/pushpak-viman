"""`tool_call` rows ↔ `ToolCallRecord` (evidence columns are JSON already redacted upstream)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.tool_call import ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.traversal import TraversalId


def tool_call_to_row(record: ToolCallRecord) -> dict[str, Any]:
    return {
        "tool_call_id": record.tool_call_id,
        "tenant_id": record.tenant_id,
        "traversal_id": record.traversal_id,
        "visit_seq": record.visit_seq,
        "node_id": record.node_id,
        "operation": record.operation,
        "op_class": record.op_class.value,
        "idempotency_key": record.idempotency_key,
        "status": record.status.value,
        "error_category": record.error_category,
        "business_reason": record.business_reason,
        "downstream_ref": record.downstream_ref,
        "request": record.request,
        "response": record.response,
        "result": record.result,
        "attempts": record.attempts,
        "latency_ms": record.latency_ms,
        "started_at": record.started_at,
        "completed_at": record.completed_at,
        "reconciled_at": record.reconciled_at,
    }


def tool_call_from_row(row: RowMapping) -> ToolCallRecord:
    return ToolCallRecord(
        tool_call_id=row["tool_call_id"],
        tenant_id=row["tenant_id"],
        traversal_id=TraversalId(row["traversal_id"]),
        visit_seq=row["visit_seq"],
        node_id=row["node_id"],
        operation=row["operation"],
        op_class=ToolOpClass(row["op_class"]),
        idempotency_key=row["idempotency_key"],
        status=ToolCallStatus(row["status"]),
        request=row["request"],
        started_at=row["started_at"],
        response=row["response"],
        result=row["result"],
        error_category=row["error_category"],
        business_reason=row["business_reason"],
        downstream_ref=row["downstream_ref"],
        attempts=row["attempts"],
        latency_ms=row["latency_ms"],
        completed_at=row["completed_at"],
        reconciled_at=row["reconciled_at"],
    )
