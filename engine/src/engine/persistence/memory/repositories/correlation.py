"""Memory twin of `PostgresCorrelationRepository`."""

from datetime import datetime

from engine.domain.correlation import Correlation
from engine.domain.traversal import TraversalId
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Created, Existing, InsertResult

type CorrelationKey = tuple[str, str, str]
CORRELATIONS: Collection[CorrelationKey, Correlation] = Collection("engine.correlation")


class MemoryCorrelationRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def register(self, correlation: Correlation) -> InsertResult[Correlation]:
        transaction = self._transaction()
        key = (correlation.tenant_id, correlation.source, correlation.correlation_key)
        lock_or_conflict(transaction, CORRELATIONS, key)
        rows = transaction.rows(CORRELATIONS)
        existing = rows.get(key)
        if existing is not None and existing.is_live(correlation.registered_at):
            return Existing(existing)
        rows[key] = correlation
        return Created(correlation)

    async def lookup(
        self, tenant_id: str, source: str, correlation_key: str, *, now: datetime
    ) -> Correlation | None:
        found = (
            self._transaction().latest_rows(CORRELATIONS).get((tenant_id, source, correlation_key))
        )
        return found if found is not None and found.is_live(now) else None

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, now: datetime, limit: int
    ) -> list[Correlation]:
        found = [
            c
            for c in self._transaction().latest_rows(CORRELATIONS).values()
            if c.traversal_id == traversal_id and c.is_live(now)
        ]
        found.sort(key=lambda c: (c.registered_at, c.source, c.correlation_key))
        return found[:limit]

    async def expire(self, *, now: datetime, limit: int) -> int:
        transaction = self._transaction()
        expired = sorted(
            (c for c in transaction.latest_rows(CORRELATIONS).values() if not c.is_live(now)),
            key=lambda c: (c.expires_at, c.source, c.correlation_key),
        )[:limit]
        rows = transaction.rows(CORRELATIONS)
        for correlation in expired:
            key = (correlation.tenant_id, correlation.source, correlation.correlation_key)
            lock_or_conflict(transaction, CORRELATIONS, key)
            rows.pop(key, None)
        return len(expired)
