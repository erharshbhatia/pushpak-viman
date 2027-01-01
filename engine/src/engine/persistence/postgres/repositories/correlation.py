"""Postgres `CorrelationRepository`: idempotent registration, live lookup, bounded expiry."""

from datetime import datetime

from sqlalchemy import delete, select, tuple_
from sqlalchemy.dialects.postgresql import insert

from engine.domain.correlation import Correlation
from engine.domain.traversal import TraversalId
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.correlation import (
    correlation_from_row,
    correlation_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import correlation as c


class PostgresCorrelationRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def register(self, correlation: Correlation) -> InsertResult[Correlation]:
        statement = (
            insert(c)
            .values(**correlation_to_row(correlation))
            .on_conflict_do_update(
                index_elements=[c.c.tenant_id, c.c.source, c.c.correlation_key],
                set_={
                    "traversal_id": correlation.traversal_id,
                    "node_id": correlation.node_id,
                    "registered_at": correlation.registered_at,
                    "expires_at": correlation.expires_at,
                },
                where=c.c.expires_at <= correlation.registered_at,
            )
            .returning(c.c.correlation_key)
        )
        # A live row stays as it is (idempotent); an expired one is taken over by the new
        # registration, since a lookup would no longer find it.
        if (await self._connection().execute(statement)).first() is not None:
            return Created(correlation)
        query = select(c).where(
            c.c.tenant_id == correlation.tenant_id,
            c.c.source == correlation.source,
            c.c.correlation_key == correlation.correlation_key,
        )
        row = (await self._connection().execute(query)).first()
        if row is None:
            raise ConcurrencyConflict(f"correlation {correlation.correlation_key!r} vanished")
        return Existing(correlation_from_row(row._mapping))

    async def lookup(
        self, tenant_id: str, source: str, correlation_key: str, *, now: datetime
    ) -> Correlation | None:
        query = select(c).where(
            c.c.tenant_id == tenant_id,
            c.c.source == source,
            c.c.correlation_key == correlation_key,
            c.c.expires_at > now,
        )
        row = (await self._connection().execute(query)).first()
        return None if row is None else correlation_from_row(row._mapping)

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, now: datetime, limit: int
    ) -> list[Correlation]:
        query = (
            select(c)
            .where(c.c.traversal_id == traversal_id, c.c.expires_at > now)
            .order_by(c.c.registered_at, c.c.source, c.c.correlation_key)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [correlation_from_row(row._mapping) for row in rows]

    async def expire(self, *, now: datetime, limit: int) -> int:
        keys = tuple_(c.c.tenant_id, c.c.source, c.c.correlation_key)
        expired = (
            select(c.c.tenant_id, c.c.source, c.c.correlation_key)
            .where(c.c.expires_at <= now)
            .order_by(c.c.expires_at, c.c.source, c.c.correlation_key)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        result = await self._connection().execute(
            delete(c).where(keys.in_(expired)).returning(c.c.correlation_key)
        )
        return len(result.all())
