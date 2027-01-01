"""Memory twin of `PostgresTraversalExportRepository`."""

from dataclasses import replace
from datetime import datetime

from engine.domain.traversal_export import TraversalExportCursor
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import LeaseLost

CURSORS: Collection[str, TraversalExportCursor] = Collection("engine.traversal_export")


class MemoryTraversalExportRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def claim(
        self, tenant_id: str, *, now: datetime, lease_until: datetime
    ) -> TraversalExportCursor | None:
        transaction = self._transaction()
        if not transaction.try_lock_latest(CURSORS, tenant_id):
            return None
        rows = transaction.rows(CURSORS)
        stored = rows.get(tenant_id) or TraversalExportCursor(tenant_id=tenant_id, next_run_at=now)
        if stored.next_run_at > now:
            return None
        claimed = replace(stored, next_run_at=lease_until)
        rows[tenant_id] = claimed
        return claimed

    async def save(
        self, cursor: TraversalExportCursor, *, lease: datetime
    ) -> TraversalExportCursor:
        transaction = self._transaction()
        lock_or_conflict(transaction, CURSORS, cursor.tenant_id)
        rows = transaction.rows(CURSORS)
        stored = rows.get(cursor.tenant_id)
        if stored is None or stored.next_run_at != lease:
            raise LeaseLost(f"traversal export of {cursor.tenant_id} is no longer claimed")
        rows[cursor.tenant_id] = cursor
        return cursor
