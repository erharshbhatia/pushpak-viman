"""`graph_active` rows ↔ `ActiveVersion`."""

from sqlalchemy import RowMapping

from engine.domain.graph_record import ActiveVersion


def active_from_row(row: RowMapping) -> ActiveVersion:
    return ActiveVersion(
        tenant_id=row["tenant_id"],
        graph_id=row["graph_id"],
        version=row["version"],
        activated_at=row["activated_at"],
        activated_by=row["activated_by"],
    )
