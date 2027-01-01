"""Postgres `WaitRepository`: at most one open wait per traversal (primary key)."""

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from engine.domain.traversal import TraversalId
from engine.domain.wait import TraversalWait
from engine.persistence.ports.errors import AlreadyExists
from engine.persistence.postgres.mappers.wait import wait_from_row, wait_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import traversal_wait as w


class PostgresWaitRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def open(self, wait: TraversalWait) -> None:
        statement = (
            insert(w)
            .values(**wait_to_row(wait))
            .on_conflict_do_nothing(index_elements=[w.c.traversal_id])
            .returning(w.c.traversal_id)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise AlreadyExists(f"traversal {wait.traversal_id} already has an open wait")

    async def get_open(self, traversal_id: TraversalId) -> TraversalWait | None:
        query = select(w).where(w.c.traversal_id == traversal_id)
        row = (await self._connection().execute(query)).first()
        return wait_from_row(row._mapping) if row is not None else None

    async def close(self, traversal_id: TraversalId) -> bool:
        statement = delete(w).where(w.c.traversal_id == traversal_id).returning(w.c.traversal_id)
        return (await self._connection().execute(statement)).first() is not None
