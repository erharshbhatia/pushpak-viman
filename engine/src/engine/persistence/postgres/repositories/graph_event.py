"""Postgres `GraphEventRepository`: append-only; listed newest first over `ix_graph_event_graph`."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert

from engine.domain.graph_event import GraphEvent
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from engine.persistence.postgres.mappers.graph_event import event_from_row, event_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import graph_event as e


def page_token(event: GraphEvent) -> str:
    return f"{event.at.isoformat()}|{event.event_id}"


def parse_token(cursor: Cursor) -> tuple[datetime, UUID]:
    at, event_id = cursor.token.split("|", 1)
    return datetime.fromisoformat(at), UUID(event_id)


class PostgresGraphEventRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def append(self, event: GraphEvent) -> InsertResult[GraphEvent]:
        statement = (
            insert(e)
            .values(**event_to_row(event))
            .on_conflict_do_nothing(index_elements=[e.c.event_id])
            .returning(e.c.event_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(event)
        row = (
            await self._connection().execute(select(e).where(e.c.event_id == event.event_id))
        ).first()
        if row is None:
            raise ConcurrencyConflict(f"graph event {event.event_id} vanished")
        return Existing(event_from_row(row._mapping))

    async def list_for(
        self, tenant_id: str, graph_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphEvent]:
        query = (
            select(e)
            .where(e.c.tenant_id == tenant_id, e.c.graph_id == graph_id)
            .order_by(e.c.at.desc(), e.c.event_id.desc())
            .limit(limit + 1)
        )
        if after is not None:
            query = query.where(tuple_(e.c.at, e.c.event_id) < tuple_(*parse_token(after)))
        rows = (await self._connection().execute(query)).all()
        items = tuple(event_from_row(row._mapping) for row in rows[:limit])
        cursor = Cursor(page_token(items[-1])) if len(rows) > limit else None
        return Page(items=items, next_cursor=cursor)
