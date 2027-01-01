"""Memory twin of `PostgresCounterRepository`."""

from datetime import datetime, timedelta

from engine.domain.counter import Counter, first_count
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Created, Existing, InsertResult

type SubjectKey = tuple[str, str, str]
COUNTERS: Collection[SubjectKey, Counter] = Collection("engine.counter")
COUNTED: Collection[tuple[str, str, str, str], datetime] = Collection("engine.counter_event")


class MemoryCounterRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def get(self, tenant_id: str, namespace: str, subject_key: str) -> Counter | None:
        return self._transaction().latest_rows(COUNTERS).get((tenant_id, namespace, subject_key))

    async def increment(
        self,
        tenant_id: str,
        namespace: str,
        subject_key: str,
        *,
        event_ref: str,
        window: timedelta,
        now: datetime,
    ) -> InsertResult[Counter]:
        transaction = self._transaction()
        key = (tenant_id, namespace, subject_key)
        lock_or_conflict(transaction, COUNTERS, key)
        counters = transaction.rows(COUNTERS)
        current = counters.get(key)
        event_key = (*key, event_ref)
        if current is not None and event_key in transaction.latest_rows(COUNTED):
            return Existing(current)
        updated = (
            first_count(
                tenant_id=tenant_id,
                namespace=namespace,
                subject_key=subject_key,
                event_ref=event_ref,
                now=now,
            )
            if current is None
            else current.counted(event_ref, window=window, now=now)
        )
        counters[key] = updated
        transaction.rows(COUNTED)[event_key] = now
        return Created(updated)

    async def reset(
        self, tenant_id: str, namespace: str, subject_key: str, *, now: datetime
    ) -> Counter | None:
        transaction = self._transaction()
        key = (tenant_id, namespace, subject_key)
        if key not in transaction.latest_rows(COUNTERS):
            return None
        lock_or_conflict(transaction, COUNTERS, key)
        counters = transaction.rows(COUNTERS)
        updated = counters[key].reset(now=now)
        counters[key] = updated
        return updated
