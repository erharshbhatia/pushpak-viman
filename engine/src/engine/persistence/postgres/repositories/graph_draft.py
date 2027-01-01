"""Postgres `GraphDraftRepository`: insert-or-return-existing on `(tenant_id, graph_id)`;
saves and deletes are conditional on `revision`."""

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.graph_record import GraphDraft
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from engine.persistence.postgres.collation import BYTE_ORDER
from engine.persistence.postgres.mappers.graph_draft import (
    draft_content,
    draft_from_row,
    draft_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import graph_draft as d


class PostgresGraphDraftRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def get(self, tenant_id: str, graph_id: str) -> GraphDraft | None:
        query = select(d).where(d.c.tenant_id == tenant_id, d.c.graph_id == graph_id)
        row = (await self._connection().execute(query)).first()
        return draft_from_row(row._mapping) if row is not None else None

    async def create(self, draft: GraphDraft) -> InsertResult[GraphDraft]:
        statement = (
            insert(d)
            .values(**draft_to_row(draft))
            .on_conflict_do_nothing(index_elements=[d.c.tenant_id, d.c.graph_id])
            .returning(d.c.graph_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(draft)
        existing = await self.get(draft.tenant_id, draft.graph_id)
        if existing is None:
            raise ConcurrencyConflict(f"draft {draft.graph_id} vanished")
        return Existing(existing)

    async def save(self, draft: GraphDraft, *, expected_revision: int) -> GraphDraft:
        statement = (
            update(d)
            .where(
                d.c.tenant_id == draft.tenant_id,
                d.c.graph_id == draft.graph_id,
                d.c.revision == expected_revision,
            )
            .values(**draft_content(draft), revision=expected_revision + 1)
            .returning(d)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return draft_from_row(row._mapping)
        raise await self._miss(draft.tenant_id, draft.graph_id, expected_revision)

    async def delete(
        self, tenant_id: str, graph_id: str, *, expected_revision: int | None = None
    ) -> GraphDraft:
        statement = delete(d).where(d.c.tenant_id == tenant_id, d.c.graph_id == graph_id)
        if expected_revision is not None:
            statement = statement.where(d.c.revision == expected_revision)
        deleted = (await self._connection().execute(statement.returning(d))).first()
        if deleted is None:
            raise await self._miss(tenant_id, graph_id, expected_revision)
        return draft_from_row(deleted._mapping)

    async def list_drafts(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphDraft]:
        graph_id = d.c.graph_id.collate(BYTE_ORDER)
        query = select(d).where(d.c.tenant_id == tenant_id).order_by(graph_id).limit(limit + 1)
        if after is not None:
            query = query.where(graph_id > after.token)
        rows = (await self._connection().execute(query)).all()
        items = tuple(draft_from_row(row._mapping) for row in rows[:limit])
        cursor = Cursor(items[-1].graph_id) if len(rows) > limit else None
        return Page(items=items, next_cursor=cursor)

    async def _miss(self, tenant_id: str, graph_id: str, revision: int | None) -> Exception:
        """Why a conditional write matched nothing: no draft, or a newer revision."""
        stored = await self.get(tenant_id, graph_id)
        if stored is None:
            return NotFound(f"graph {graph_id} has no draft")
        return ConcurrencyConflict(
            f"draft {graph_id} is at revision {stored.revision}, not {revision}"
        )
