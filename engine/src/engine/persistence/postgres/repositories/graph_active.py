"""Postgres `ActiveGraphRepository`: lock the target `graph` row `FOR SHARE` and require it
PUBLISHED, then upsert on `(tenant_id, graph_id)`.

The share lock is what makes `set` and `GraphRepository.retire` exclusive: the foreign key
alone takes only `KEY SHARE`, which a status update does not wait for.
"""

from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert

from engine.domain.graph_record import ActiveVersion, GraphStatus
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.postgres.collation import BYTE_ORDER
from engine.persistence.postgres.mappers.graph_active import active_from_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import graph as g
from engine.persistence.postgres.tables import graph_active as a


class PostgresActiveGraphRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def get(self, tenant_id: str, graph_id: str) -> ActiveVersion | None:
        query = select(a).where(a.c.tenant_id == tenant_id, a.c.graph_id == graph_id)
        row = (await self._connection().execute(query)).first()
        return active_from_row(row._mapping) if row is not None else None

    async def lock_active_set(self, tenant_id: str) -> None:
        name = f"graph_active:{tenant_id}"
        await self._connection().execute(select(func.pg_advisory_xact_lock(func.hashtext(name))))

    async def set(
        self, tenant_id: str, graph_id: str, version: int, *, now: datetime, by: str
    ) -> ActiveVersion:
        target = (
            select(g.c.status)
            .where(g.c.tenant_id == tenant_id, g.c.graph_id == graph_id, g.c.version == version)
            .with_for_update(read=True)
        )
        connection = self._connection()
        stored = (await connection.execute(target)).first()
        if stored is None:
            raise NotFound(f"graph {graph_id}@{version} does not exist")
        if stored.status != GraphStatus.PUBLISHED.value:
            raise ConcurrencyConflict(f"graph {graph_id}@{version} is retired")
        values = {"version": version, "activated_at": now, "activated_by": by}
        statement = (
            insert(a)
            .values(tenant_id=tenant_id, graph_id=graph_id, **values)
            .on_conflict_do_update(index_elements=[a.c.tenant_id, a.c.graph_id], set_=values)
            .returning(a)
        )
        row = (await connection.execute(statement)).one()
        return active_from_row(row._mapping)

    async def clear(self, tenant_id: str, graph_id: str) -> ActiveVersion | None:
        statement = (
            delete(a).where(a.c.tenant_id == tenant_id, a.c.graph_id == graph_id).returning(a)
        )
        row = (await self._connection().execute(statement)).first()
        return active_from_row(row._mapping) if row is not None else None

    async def list_active(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[ActiveVersion]:
        graph_id = a.c.graph_id.collate(BYTE_ORDER)
        query = select(a).where(a.c.tenant_id == tenant_id).order_by(graph_id).limit(limit + 1)
        if after is not None:
            query = query.where(graph_id > after.token)
        rows = (await self._connection().execute(query)).all()
        items = tuple(active_from_row(row._mapping) for row in rows[:limit])
        cursor = Cursor(items[-1].graph_id) if len(rows) > limit else None
        return Page(items=items, next_cursor=cursor)
