"""Memory twin of `PostgresActiveGraphRepository`.

Memory twins do not enforce foreign keys in general; this one checks the pointer's target
because refusing an unknown or retired version is part of the port's contract. It locks the
target graph row, which emulates Postgres's `FOR SHARE` against a concurrent `retire`.
"""

from datetime import datetime

from engine.domain.graph_record import ActiveVersion, GraphStatus
from engine.persistence.memory.repositories.graph import GRAPHS
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Cursor, Page

ACTIVE: Collection[tuple[str, str], ActiveVersion] = Collection("engine.graph_active")
SET_LOCKS: Collection[str, bool] = Collection("engine.graph_active#set_locks")
"""Per-tenant keys emulating the Postgres advisory lock of `lock_active_set`."""


class MemoryActiveGraphRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def get(self, tenant_id: str, graph_id: str) -> ActiveVersion | None:
        return self._transaction().latest_rows(ACTIVE).get((tenant_id, graph_id))

    async def lock_active_set(self, tenant_id: str) -> None:
        lock_or_conflict(self._transaction(), SET_LOCKS, tenant_id)

    async def set(
        self, tenant_id: str, graph_id: str, version: int, *, now: datetime, by: str
    ) -> ActiveVersion:
        transaction = self._transaction()
        target = (tenant_id, graph_id, version)
        lock_or_conflict(transaction, GRAPHS, target)
        stored = transaction.rows(GRAPHS).get(target)
        if stored is None:
            raise NotFound(f"graph {graph_id}@{version} does not exist")
        if stored.status is not GraphStatus.PUBLISHED:
            raise ConcurrencyConflict(f"graph {graph_id}@{version} is retired")
        lock_or_conflict(transaction, ACTIVE, (tenant_id, graph_id))
        pointer = ActiveVersion(
            tenant_id=tenant_id,
            graph_id=graph_id,
            version=version,
            activated_at=now,
            activated_by=by,
        )
        transaction.rows(ACTIVE)[(tenant_id, graph_id)] = pointer
        return pointer

    async def clear(self, tenant_id: str, graph_id: str) -> ActiveVersion | None:
        transaction = self._transaction()
        lock_or_conflict(transaction, ACTIVE, (tenant_id, graph_id))
        return transaction.rows(ACTIVE).pop((tenant_id, graph_id), None)

    async def list_active(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[ActiveVersion]:
        rows = self._transaction().latest_rows(ACTIVE)
        ids = sorted(
            g for (tenant, g) in rows if tenant == tenant_id and (after is None or g > after.token)
        )
        items = tuple(rows[(tenant_id, g)] for g in ids[:limit])
        cursor = Cursor(items[-1].graph_id) if len(ids) > limit else None
        return Page(items=items, next_cursor=cursor)
