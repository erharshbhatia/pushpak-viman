"""Postgres `EventInboxRepository`: dedupe on `(tenant, source, event_id)`; deliver once."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.inbox import InboxEvent, InboxStatus
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.event_inbox import inbox_from_row, inbox_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import event_inbox as e

DELIVERABLE = (InboxStatus.RECEIVED.value, InboxStatus.UNMATCHED.value)


class PostgresEventInboxRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def store(self, event: InboxEvent) -> InsertResult[InboxEvent]:
        statement = (
            insert(e)
            .values(**inbox_to_row(event))
            .on_conflict_do_nothing(index_elements=[e.c.tenant_id, e.c.source, e.c.event_id])
            .returning(e.c.inbox_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(event)
        query = select(e).where(
            e.c.tenant_id == event.tenant_id,
            e.c.source == event.source,
            e.c.event_id == event.event_id,
        )
        row = (await self._connection().execute(query)).first()
        if row is None:
            raise ConcurrencyConflict(f"inbox event {event.source}:{event.event_id} vanished")
        return Existing(inbox_from_row(row._mapping))

    async def lock_key(self, tenant_id: str, *, correlation_source: str, key: str) -> None:
        name = f"event_inbox:{tenant_id}:{correlation_source}:{key}"
        await self._connection().execute(select(func.pg_advisory_xact_lock(func.hashtext(name))))

    async def get(self, inbox_id: UUID) -> InboxEvent | None:
        row = (await self._connection().execute(select(e).where(e.c.inbox_id == inbox_id))).first()
        return inbox_from_row(row._mapping) if row is not None else None

    async def mark_matched(
        self, inbox_id: UUID, *, traversal_id: UUID, now: datetime
    ) -> InboxEvent:
        statement = (
            update(e)
            .where(e.c.inbox_id == inbox_id, e.c.status.in_(DELIVERABLE))
            .values(status=InboxStatus.MATCHED.value, traversal_id=traversal_id, matched_at=now)
            .returning(e)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return inbox_from_row(row._mapping)
        stored = await self.get(inbox_id)
        if stored is None:
            raise NotFound(f"inbox event {inbox_id} does not exist")
        raise ConcurrencyConflict(f"inbox event {inbox_id} is already {stored.status}")

    async def list_unmatched_by_key(
        self, tenant_id: str, *, source: str, correlation_key: str, limit: int
    ) -> list[InboxEvent]:
        query = (
            select(e)
            .where(
                e.c.tenant_id == tenant_id,
                e.c.source == source,
                e.c.correlation_key == correlation_key,
                e.c.status == InboxStatus.UNMATCHED.value,
            )
            .order_by(e.c.received_at, e.c.inbox_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [inbox_from_row(row._mapping) for row in rows]

    async def expire_unmatched(self, *, now: datetime, limit: int) -> list[InboxEvent]:
        due = (
            select(e.c.inbox_id)
            .where(e.c.status == InboxStatus.UNMATCHED.value, e.c.expires_at <= now)
            .order_by(e.c.expires_at, e.c.inbox_id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        statement = (
            update(e)
            .where(e.c.inbox_id.in_(due))
            .values(status=InboxStatus.EXPIRED.value)
            .returning(e)
        )
        rows = (await self._connection().execute(statement)).all()
        expired = [inbox_from_row(row._mapping) for row in rows]
        return sorted(expired, key=lambda event: (event.expires_at, event.inbox_id))

    async def list_expired(self, tenant_id: str, *, limit: int) -> list[InboxEvent]:
        query = (
            select(e)
            .where(e.c.tenant_id == tenant_id, e.c.status == InboxStatus.EXPIRED.value)
            .order_by(e.c.expires_at.desc(), e.c.inbox_id.desc())
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [inbox_from_row(row._mapping) for row in rows]
