"""Postgres `GraphRepository`: insert-or-return-existing on `(tenant_id, graph_id, version)`;
retire is a conditional `UPDATE` from PUBLISHED."""

from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, literal, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.graph_record import GraphKindName, GraphStatus, GraphVersionRef, PublishedGraph
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from engine.persistence.postgres.collation import BYTE_ORDER
from engine.persistence.postgres.mappers.graph import graph_from_row, graph_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import graph as g

_RESOLVABLE = (GraphStatus.PUBLISHED, GraphStatus.RETIRED)


class PostgresGraphRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def publish(self, graph: PublishedGraph) -> InsertResult[PublishedGraph]:
        statement = (
            insert(g)
            .values(**graph_to_row(graph))
            .on_conflict_do_nothing(index_elements=[g.c.tenant_id, g.c.graph_id, g.c.version])
            .returning(g.c.graph_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(graph)
        existing = await self.get(graph.tenant_id, graph.graph_id, graph.version)
        if existing is None:
            raise ConcurrencyConflict(f"graph {graph.graph_id}@{graph.version} vanished")
        return Existing(existing)

    async def get(self, tenant_id: str, graph_id: str, version: int) -> PublishedGraph | None:
        query = select(g).where(
            g.c.tenant_id == tenant_id, g.c.graph_id == graph_id, g.c.version == version
        )
        row = (await self._connection().execute(query)).first()
        return graph_from_row(row._mapping) if row is not None else None

    async def list_published(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        return await self._by_ref(tenant_id, (GraphStatus.PUBLISHED,), limit=limit, after=after)

    async def next_version(self, tenant_id: str, graph_id: str) -> int:
        query = select(func.coalesce(func.max(g.c.version), 0) + 1).where(
            g.c.tenant_id == tenant_id, g.c.graph_id == graph_id
        )
        return int((await self._connection().execute(query)).scalar_one())

    async def list_versions(
        self, tenant_id: str, graph_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        query = (
            select(g)
            .where(g.c.tenant_id == tenant_id, g.c.graph_id == graph_id)
            .order_by(g.c.version)
            .limit(limit + 1)
        )
        if after is not None:
            query = query.where(g.c.version > int(after.token))
        rows = (await self._connection().execute(query)).all()
        items = tuple(graph_from_row(row._mapping) for row in rows[:limit])
        cursor = Cursor(str(items[-1].version)) if len(rows) > limit else None
        return Page(items=items, next_cursor=cursor)

    async def retire(
        self, tenant_id: str, graph_id: str, version: int, *, now: datetime, by: str
    ) -> PublishedGraph:
        statement = (
            update(g)
            .where(
                g.c.tenant_id == tenant_id,
                g.c.graph_id == graph_id,
                g.c.version == version,
                g.c.status == GraphStatus.PUBLISHED.value,
            )
            .values(status=GraphStatus.RETIRED.value, retired_at=now, retired_by=by)
            .returning(g)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return graph_from_row(row._mapping)
        if await self.get(tenant_id, graph_id, version) is None:
            raise NotFound(f"graph {graph_id}@{version} does not exist")
        raise ConcurrencyConflict(f"graph {graph_id}@{version} is already retired")

    async def list_resolvable(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        return await self._by_ref(tenant_id, _RESOLVABLE, limit=limit, after=after)

    async def list_resolvable_refs(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphVersionRef]:
        graph_id_order = g.c.graph_id.collate(BYTE_ORDER)
        query = (
            select(g.c.graph_id, g.c.version, g.c.kind, g.c.status, g.c.checksum)
            .where(g.c.tenant_id == tenant_id, g.c.status.in_([s.value for s in _RESOLVABLE]))
            .order_by(graph_id_order, g.c.version)
            .limit(limit + 1)
        )
        rows = (await self._connection().execute(_after(query, after))).all()
        items = tuple(
            GraphVersionRef(
                graph_id=row.graph_id,
                version=row.version,
                kind=GraphKindName(row.kind),
                status=GraphStatus(row.status),
                checksum=row.checksum,
            )
            for row in rows[:limit]
        )
        more = len(rows) > limit
        cursor = Cursor(f"{items[-1].graph_id}@{items[-1].version}") if more else None
        return Page(items=items, next_cursor=cursor)

    async def _by_ref(
        self,
        tenant_id: str,
        statuses: tuple[GraphStatus, ...],
        *,
        limit: int,
        after: Cursor | None,
    ) -> Page[PublishedGraph]:
        """Keyset page over `(graph_id, version)` in byte order; the cursor is
        `graph_id@version`."""
        graph_id_order = g.c.graph_id.collate(BYTE_ORDER)
        query = (
            select(g)
            .where(g.c.tenant_id == tenant_id, g.c.status.in_([s.value for s in statuses]))
            .order_by(graph_id_order, g.c.version)
            .limit(limit + 1)
        )
        rows = (await self._connection().execute(_after(query, after))).all()
        items = tuple(graph_from_row(row._mapping) for row in rows[:limit])
        more = len(rows) > limit
        cursor = Cursor(f"{items[-1].graph_id}@{items[-1].version}") if more else None
        return Page(items=items, next_cursor=cursor)


def _after[Q: Select[Any]](query: Q, after: Cursor | None) -> Q:
    """Keyset continuation after the cursor `graph_id@version`, in byte order."""
    if after is None:
        return query
    graph_id, _, version = after.token.rpartition("@")
    position = tuple_(g.c.graph_id.collate(BYTE_ORDER), g.c.version)
    return query.where(position > tuple_(literal(graph_id), literal(int(version))))
