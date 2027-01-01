"""Postgres `TimerRepository`: `claim_due` is `FOR UPDATE SKIP LOCKED` over the due index."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import TraversalId
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict
from engine.persistence.postgres.mappers.timer import timer_from_row, timer_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import traversal_timer as tm

_LIVE = tm.c.fired_at.is_(None) & tm.c.cancelled_at.is_(None)


class PostgresTimerRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def schedule(self, timer: Timer) -> None:
        connection = self._connection()
        # A savepoint keeps the caller's transaction usable when the partial unique index
        # (one live timer per node and purpose) rejects the insert.
        try:
            async with connection.begin_nested():
                await connection.execute(tm.insert().values(**timer_to_row(timer)))
        except IntegrityError as error:
            raise AlreadyExists(
                f"traversal {timer.traversal_id} already has a live {timer.purpose} timer "
                f"for node {timer.node_id!r}"
            ) from error

    async def get(self, timer_id: UUID) -> Timer | None:
        row = (
            await self._connection().execute(select(tm).where(tm.c.timer_id == timer_id))
        ).first()
        return timer_from_row(row._mapping) if row is not None else None

    async def cancel_for(
        self, traversal_id: TraversalId, *, node_id: str, purpose: TimerPurpose, now: datetime
    ) -> int:
        statement = (
            update(tm)
            .where(
                tm.c.traversal_id == traversal_id,
                tm.c.node_id == node_id,
                tm.c.purpose == purpose.value,
                _LIVE,
            )
            .values(cancelled_at=now)
            .returning(tm.c.timer_id)
        )
        return len((await self._connection().execute(statement)).all())

    async def cancel_all(self, traversal_id: TraversalId, *, now: datetime) -> int:
        statement = (
            update(tm)
            .where(tm.c.traversal_id == traversal_id, _LIVE)
            .values(cancelled_at=now)
            .returning(tm.c.timer_id)
        )
        return len((await self._connection().execute(statement)).all())

    async def claim_due(self, *, now: datetime, limit: int) -> list[Timer]:
        query = (
            select(tm)
            .where(tm.c.due_at <= now, _LIVE)
            .order_by(tm.c.due_at, tm.c.timer_id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._connection().execute(query)).all()
        return [timer_from_row(row._mapping) for row in rows]

    async def mark_fired(self, timer_id: UUID, *, now: datetime) -> Timer:
        statement = (
            update(tm).where(tm.c.timer_id == timer_id, _LIVE).values(fired_at=now).returning(tm)
        )
        row = (await self._connection().execute(statement)).first()
        if row is None:
            raise ConcurrencyConflict(f"timer {timer_id} is not live")
        return timer_from_row(row._mapping)

    async def list_live(self, traversal_id: TraversalId, *, limit: int) -> list[Timer]:
        query = (
            select(tm)
            .where(tm.c.traversal_id == traversal_id, _LIVE)
            .order_by(tm.c.due_at, tm.c.timer_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [timer_from_row(row._mapping) for row in rows]
