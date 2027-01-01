"""`support_case` rows ↔ `Case` (`customer_ref` is PII-adjacent and `details` holds what the
customer said: both mapped here only)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.case import Case, CaseId, CaseOwner, CaseStatus
from engine.persistence.postgres.mappers.json_fields import obj


def case_to_row(case: Case) -> dict[str, Any]:
    return {
        "case_id": case.case_id,
        "tenant_id": case.tenant_id,
        "customer_ref": case.customer_ref,
        "status": case.status.value,
        "owner": case.owner.value,
        "priority": case.priority,
        "version": case.version,
        "opened_at": case.opened_at,
        "closed_at": case.closed_at,
        "intent": case.intent,
        "details": dict(case.details),
    }


def case_from_row(row: RowMapping) -> Case:
    return Case(
        case_id=CaseId(row["case_id"]),
        tenant_id=row["tenant_id"],
        customer_ref=row["customer_ref"],
        status=CaseStatus(row["status"]),
        owner=CaseOwner(row["owner"]),
        priority=row["priority"],
        version=row["version"],
        opened_at=row["opened_at"],
        closed_at=row["closed_at"],
        intent=row["intent"],
        details=obj(row["details"], "support_case.details"),
    )
