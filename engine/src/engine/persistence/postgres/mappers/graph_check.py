"""`graph_check_run` rows ↔ `CheckRun`."""

from typing import Any
from uuid import UUID

from sqlalchemy import RowMapping

from engine.domain.graph_check import CheckRun, CheckRunId, CheckRunKind, CheckRunStatus


def check_run_to_row(run: CheckRun) -> dict[str, Any]:
    return {
        "check_id": run.check_id,
        "tenant_id": run.tenant_id,
        "graph_id": run.graph_id,
        "draft_revision": run.draft_revision,
        "candidate_checksum": run.candidate_checksum,
        "status": run.status.value,
        "requested_at": run.requested_at,
        "requested_by": run.requested_by,
        "lease_owner": run.lease_owner,
        "lease_expires_at": run.lease_expires_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "report": dict(run.report) if run.report is not None else None,
        "attempts": run.attempts,
        "kind": run.kind.value,
        "suggestion_ids": [str(value) for value in run.suggestion_ids],
        "scenario_ids": list(run.scenario_ids),
        "graph_version": run.graph_version,
    }


def check_run_from_row(row: RowMapping) -> CheckRun:
    return CheckRun(
        check_id=CheckRunId(row["check_id"]),
        tenant_id=row["tenant_id"],
        graph_id=row["graph_id"],
        draft_revision=row["draft_revision"],
        candidate_checksum=row["candidate_checksum"],
        status=CheckRunStatus(row["status"]),
        requested_at=row["requested_at"],
        requested_by=row["requested_by"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        report=row["report"],
        attempts=row["attempts"],
        kind=CheckRunKind(row["kind"]),
        suggestion_ids=tuple(UUID(value) for value in row["suggestion_ids"]),
        graph_version=row["graph_version"],
        scenario_ids=tuple(row["scenario_ids"]),
    )
