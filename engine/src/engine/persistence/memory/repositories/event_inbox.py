"""Memory twin of `PostgresEventInboxRepository`."""

from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.inbox import InboxEvent, InboxStatus
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

type InboxKey = tuple[str, str, str]
INBOX: Collection[InboxKey, InboxEvent] = Collection("engine.event_inbox")
KEY_LOCKS: Collection[InboxKey, bool] = Collection("engine.event_inbox#key_locks")
"""Lock keys emulating the Postgres advisory lock of `lock_key`."""

DELIVERABLE = frozenset({InboxStatus.RECEIVED, InboxStatus.UNMATCHED})


def _key(event: InboxEvent) -> InboxKey:
    return (event.tenant_id, event.source, event.event_id)


class MemoryEventInboxRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def store(self, event: InboxEvent) -> InsertResult[InboxEvent]:
        transaction = self._transaction()
        key = _key(event)
        lock_or_conflict(transaction, INBOX, key)
        rows = transaction.rows(INBOX)
        existing = rows.get(key)
        if existing is not None:
            return Existing(existing)
        rows[key] = event
        return Created(event)

    async def lock_key(self, tenant_id: str, *, correlation_source: str, key: str) -> None:
        lock_or_conflict(self._transaction(), KEY_LOCKS, (tenant_id, correlation_source, key))

    async def get(self, inbox_id: UUID) -> InboxEvent | None:
        rows = self._transaction().latest_rows(INBOX)
        return next((e for e in rows.values() if e.inbox_id == inbox_id), None)

    async def mark_matched(
        self, inbox_id: UUID, *, traversal_id: UUID, now: datetime
    ) -> InboxEvent:
        transaction = self._transaction()
        found = await self.get(inbox_id)
        if found is None:
            raise NotFound(f"inbox event {inbox_id} does not exist")
        key = _key(found)
        lock_or_conflict(transaction, INBOX, key)
        rows = transaction.rows(INBOX)
        stored = rows[key]
        if stored.status not in DELIVERABLE:
            raise ConcurrencyConflict(f"inbox event {inbox_id} is already {stored.status}")
        matched = replace(
            stored, status=InboxStatus.MATCHED, traversal_id=traversal_id, matched_at=now
        )
        rows[key] = matched
        return matched

    async def list_unmatched_by_key(
        self, tenant_id: str, *, source: str, correlation_key: str, limit: int
    ) -> list[InboxEvent]:
        found = [
            e
            for e in self._transaction().latest_rows(INBOX).values()
            if e.tenant_id == tenant_id
            and e.source == source
            and e.correlation_key == correlation_key
            and e.status is InboxStatus.UNMATCHED
        ]
        found.sort(key=lambda e: (e.received_at, e.inbox_id))
        return found[:limit]

    async def expire_unmatched(self, *, now: datetime, limit: int) -> list[InboxEvent]:
        transaction = self._transaction()
        due = [
            (key, e)
            for key, e in transaction.latest_rows(INBOX).items()
            if e.status is InboxStatus.UNMATCHED and e.expires_at <= now
        ]
        due.sort(key=lambda item: (item[1].expires_at, item[1].inbox_id))
        expired: list[InboxEvent] = []
        for key, _ in due[:limit]:
            if not transaction.try_lock_latest(INBOX, key):
                continue  # like SKIP LOCKED: a concurrent unit of work is delivering it
            rows = transaction.rows(INBOX)
            stored = rows[key]
            if stored.status is not InboxStatus.UNMATCHED:
                continue
            rows[key] = replace(stored, status=InboxStatus.EXPIRED)
            expired.append(rows[key])
        return expired

    async def list_expired(self, tenant_id: str, *, limit: int) -> list[InboxEvent]:
        found = [
            e
            for e in self._transaction().latest_rows(INBOX).values()
            if e.tenant_id == tenant_id and e.status is InboxStatus.EXPIRED
        ]
        found.sort(key=lambda e: (e.expires_at, e.inbox_id), reverse=True)
        return found[:limit]
