"""Memory twin of `PostgresGraphRepository`."""

from dataclasses import replace
from datetime import datetime

from engine.domain.graph_record import GraphStatus, GraphVersionRef, PublishedGraph
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page

type GraphKey = tuple[str, str, int]
GRAPHS: Collection[GraphKey, PublishedGraph] = Collection("engine.graph")

_RESOLVABLE = frozenset({GraphStatus.PUBLISHED, GraphStatus.RETIRED})


class MemoryGraphRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def publish(self, graph: PublishedGraph) -> InsertResult[PublishedGraph]:
        transaction = self._transaction()
        key = (graph.tenant_id, graph.graph_id, graph.version)
        lock_or_conflict(transaction, GRAPHS, key)
        rows = transaction.rows(GRAPHS)
        existing = rows.get(key)
        if existing is not None:
            return Existing(existing)
        rows[key] = graph
        return Created(graph)

    async def get(self, tenant_id: str, graph_id: str, version: int) -> PublishedGraph | None:
        return self._transaction().latest_rows(GRAPHS).get((tenant_id, graph_id, version))

    async def list_published(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        return self._by_ref(tenant_id, frozenset({GraphStatus.PUBLISHED}), limit, after)

    async def next_version(self, tenant_id: str, graph_id: str) -> int:
        rows = self._transaction().latest_rows(GRAPHS)
        versions = [v for (tenant, g, v) in rows if tenant == tenant_id and g == graph_id]
        return max(versions, default=0) + 1

    async def list_versions(
        self, tenant_id: str, graph_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        rows = self._transaction().latest_rows(GRAPHS)
        start = int(after.token) if after is not None else 0
        versions = sorted(
            v for (tenant, g, v) in rows if (tenant, g) == (tenant_id, graph_id) and v > start
        )
        items = tuple(rows[(tenant_id, graph_id, v)] for v in versions[:limit])
        cursor = Cursor(str(items[-1].version)) if len(versions) > limit else None
        return Page(items=items, next_cursor=cursor)

    async def retire(
        self, tenant_id: str, graph_id: str, version: int, *, now: datetime, by: str
    ) -> PublishedGraph:
        transaction = self._transaction()
        key = (tenant_id, graph_id, version)
        lock_or_conflict(transaction, GRAPHS, key)
        rows = transaction.rows(GRAPHS)
        stored = rows.get(key)
        if stored is None:
            raise NotFound(f"graph {graph_id}@{version} does not exist")
        if stored.status is not GraphStatus.PUBLISHED:
            raise ConcurrencyConflict(f"graph {graph_id}@{version} is already retired")
        retired = replace(stored, status=GraphStatus.RETIRED, retired_at=now, retired_by=by)
        rows[key] = retired
        return retired

    async def list_resolvable(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[PublishedGraph]:
        return self._by_ref(tenant_id, _RESOLVABLE, limit, after)

    async def list_resolvable_refs(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphVersionRef]:
        page = self._by_ref(tenant_id, _RESOLVABLE, limit, after)
        items = tuple(
            GraphVersionRef(
                graph_id=row.graph_id,
                version=row.version,
                kind=row.kind,
                status=row.status,
                checksum=row.checksum,
            )
            for row in page.items
        )
        return Page(items=items, next_cursor=page.next_cursor)

    def _by_ref(
        self,
        tenant_id: str,
        statuses: frozenset[GraphStatus],
        limit: int,
        after: Cursor | None,
    ) -> Page[PublishedGraph]:
        rows = self._transaction().latest_rows(GRAPHS)
        position: tuple[str, int] | None = None
        if after is not None:
            graph_id, _, version = after.token.rpartition("@")
            position = (graph_id, int(version))
        keys = sorted(
            (g, v)
            for (tenant, g, v), row in rows.items()
            if tenant == tenant_id
            and row.status in statuses
            and (position is None or (g, v) > position)
        )
        items = tuple(rows[(tenant_id, g, v)] for g, v in keys[:limit])
        more = len(keys) > limit
        cursor = Cursor(f"{items[-1].graph_id}@{items[-1].version}") if more else None
        return Page(items=items, next_cursor=cursor)
