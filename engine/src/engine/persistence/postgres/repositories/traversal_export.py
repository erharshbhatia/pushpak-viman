"""Postgres `TraversalExportRepository`: claim and save are conditional updates of one row."""

from datetime import datetime

from sqlalchemy import RowMapping, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from engine.domain.traversal import TraversalId
from engine.domain.traversal_export import TraversalExportCursor
from engine.domain.turn import TurnId
from engine.persistence.ports.errors import LeaseLost
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import traversal_export as te


class PostgresTraversalExportRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def claim(
        self, tenant_id: str, *, now: datetime, lease_until: datetime
    ) -> TraversalExportCursor | None:
        connection = self._connection()
        await connection.execute(
            pg_insert(te).values(tenant_id=tenant_id, next_run_at=now).on_conflict_do_nothing()
        )
        due = (
            select(te.c.tenant_id)
            .where(te.c.tenant_id == tenant_id, te.c.next_run_at <= now)
            .with_for_update(skip_locked=True)
        )
        if (await connection.execute(due)).first() is None:
            return None
        claimed = await connection.execute(
            update(te)
            .where(te.c.tenant_id == tenant_id)
            .values(next_run_at=lease_until)
            .returning(te)
        )
        return _cursor_from_row(claimed.one()._mapping)

    async def save(
        self, cursor: TraversalExportCursor, *, lease: datetime
    ) -> TraversalExportCursor:
        saved = await self._connection().execute(
            update(te)
            .where(te.c.tenant_id == cursor.tenant_id, te.c.next_run_at == lease)
            .values(
                next_run_at=cursor.next_run_at,
                sent_until=cursor.sent_until,
                sent_id=cursor.sent_id,
                turns_sent_until=cursor.turns_sent_until,
                turns_sent_id=cursor.turns_sent_id,
            )
            .returning(te.c.tenant_id)
        )
        if saved.first() is None:
            raise LeaseLost(f"traversal export of {cursor.tenant_id} is no longer claimed")
        return cursor


def _cursor_from_row(row: RowMapping) -> TraversalExportCursor:
    sent_id = row["sent_id"]
    turns_sent_id = row["turns_sent_id"]
    return TraversalExportCursor(
        tenant_id=row["tenant_id"],
        next_run_at=row["next_run_at"],
        sent_until=row["sent_until"],
        sent_id=TraversalId(sent_id) if sent_id is not None else None,
        turns_sent_until=row["turns_sent_until"],
        turns_sent_id=TurnId(turns_sent_id) if turns_sent_id is not None else None,
    )
