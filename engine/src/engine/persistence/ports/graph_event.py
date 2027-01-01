"""`GraphEventRepository` (`graph_event`): append-only audit trail of stored graphs."""

from typing import Protocol

from engine.domain.graph_event import GraphEvent
from engine.persistence.ports.results import Cursor, InsertResult, Page


class GraphEventRepository(Protocol):
    async def append(self, event: GraphEvent) -> InsertResult[GraphEvent]:
        """Insert `event`. A repeated `event_id` inserts nothing and returns the stored event
        (`Existing`)."""
        ...

    async def list_for(
        self, tenant_id: str, graph_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[GraphEvent]:
        """Events of `graph_id`, newest first (`at`, then `event_id`), at most `limit`."""
        ...
