"""Memory twin of `PostgresGraphEventRepository`."""

from datetime import datetime
from uuid import UUID

from engine.domain.graph_event import GraphEvent
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page

EVENTS: Collection[UUID, GraphEvent] = Collection("engine.graph_event")


def page_token(event: GraphEvent) -> str:
    return f"{event.at.isoformat()}|{event.event_id}"


def parse_token(cursor: Cursor) -> tuple[datetime, UUID]:
    at, event_id = cursor.token.split("|", 1)
    return datetime.fromisoformat(at), UUID(event_id)


class MemoryGraphEventRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def append(self, event: GraphEvent) -> InsertResult[GraphEvent]:
        transaction = self._transaction()
        lock_or_conflict(transaction, EVENTS, event.event_id)
        rows = transaction.rows(EVENTS)
        existing = rows.get(event.event_id)
        if existing is not None:
            return Existing(existing)
        rows[event.event_id] = event
        return Created(event)

    async def list_for(
        self, tenant_id: str, graph_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphEvent]:
        events = sorted(
            (
                event
                for event in self._transaction().latest_rows(EVENTS).values()
                if event.tenant_id == tenant_id and event.graph_id == graph_id
            ),
            key=lambda event: (event.at, event.event_id),
            reverse=True,
        )
        if after is not None:
            position = parse_token(after)
            events = [event for event in events if (event.at, event.event_id) < position]
        items = tuple(events[:limit])
        cursor = Cursor(page_token(items[-1])) if len(events) > limit else None
        return Page(items=items, next_cursor=cursor)
