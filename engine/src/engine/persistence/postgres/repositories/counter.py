"""Postgres `CounterRepository`: increments serialize on the counter row (`FOR UPDATE`) and
dedupe on `counter_event` (correct under concurrent conversations)."""

from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.counter import Counter, first_count
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.counter import counter_from_row, counter_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import counter as k
from engine.persistence.postgres.tables import counter_event as ke


class PostgresCounterRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def get(self, tenant_id: str, namespace: str, subject_key: str) -> Counter | None:
        return await self._select(tenant_id, namespace, subject_key, lock=False)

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
        first = first_count(
            tenant_id=tenant_id,
            namespace=namespace,
            subject_key=subject_key,
            event_ref=event_ref,
            now=now,
        )
        created = (
            insert(k)
            .values(**counter_to_row(first))
            .on_conflict_do_nothing(index_elements=[k.c.tenant_id, k.c.namespace, k.c.subject_key])
            .returning(k.c.count)
        )
        if (await self._connection().execute(created)).first() is not None:
            await self._record_event(first, event_ref, now)
            return Created(first)
        # The row exists (maybe committed by a concurrent increment we just waited for):
        # lock it so increments of one subject serialize, then dedupe on the event.
        current = await self._select(tenant_id, namespace, subject_key, lock=True)
        if current is None:
            raise ConcurrencyConflict(f"counter {namespace}/{subject_key} vanished")
        if not await self._record_event(current, event_ref, now):
            return Existing(current)
        counted = current.counted(event_ref, window=window, now=now)
        await self._update(counted)
        return Created(counted)

    async def reset(
        self, tenant_id: str, namespace: str, subject_key: str, *, now: datetime
    ) -> Counter | None:
        current = await self._select(tenant_id, namespace, subject_key, lock=True)
        if current is None:
            return None
        updated = current.reset(now=now)
        await self._update(updated)
        return updated

    async def _select(
        self, tenant_id: str, namespace: str, subject_key: str, *, lock: bool
    ) -> Counter | None:
        query = select(k).where(
            k.c.tenant_id == tenant_id, k.c.namespace == namespace, k.c.subject_key == subject_key
        )
        if lock:
            query = query.with_for_update()
        row = (await self._connection().execute(query)).first()
        return None if row is None else counter_from_row(row._mapping)

    async def _record_event(self, counter: Counter, event_ref: str, now: datetime) -> bool:
        """Insert the `counter_event` row; False when this event was already counted."""
        statement = (
            insert(ke)
            .values(
                tenant_id=counter.tenant_id,
                namespace=counter.namespace,
                subject_key=counter.subject_key,
                event_ref=event_ref,
                counted_at=now,
            )
            .on_conflict_do_nothing()
            .returning(ke.c.event_ref)
        )
        return (await self._connection().execute(statement)).first() is not None

    async def _update(self, counter: Counter) -> None:
        values = counter_to_row(counter)
        await self._connection().execute(
            update(k)
            .where(
                k.c.tenant_id == counter.tenant_id,
                k.c.namespace == counter.namespace,
                k.c.subject_key == counter.subject_key,
            )
            .values(**values)
        )
