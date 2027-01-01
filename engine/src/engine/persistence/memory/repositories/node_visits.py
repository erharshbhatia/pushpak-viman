"""Memory twin of `PostgresNodeVisitRepository`."""

from collections.abc import Sequence

from engine.domain.traversal import TraversalId
from engine.domain.visit import NodeVisit, VisitStatus
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists
from engine.persistence.ports.results import Cursor, Page

VISITS: Collection[tuple[TraversalId, int], NodeVisit] = Collection("engine.node_visit")


class MemoryNodeVisitRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def append(self, visit: NodeVisit) -> None:
        transaction = self._transaction()
        key = (TraversalId(visit.traversal_id), visit.visit_seq)
        lock_or_conflict(transaction, VISITS, key)
        rows = transaction.rows(VISITS)
        if key in rows:
            raise AlreadyExists(
                f"visit {visit.visit_seq} of traversal {visit.traversal_id} is already recorded"
            )
        rows[key] = visit

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[NodeVisit]:
        start = int(after.token) if after is not None else 0
        visits = self._visits(traversal_id)
        remaining = [v for v in visits if v.visit_seq > start]
        items = tuple(remaining[:limit])
        cursor = Cursor(str(items[-1].visit_seq)) if len(remaining) > limit else None
        return Page(items=items, next_cursor=cursor)

    async def last_completed(self, traversal_id: TraversalId) -> NodeVisit | None:
        completed = [v for v in self._visits(traversal_id) if v.status is VisitStatus.COMPLETED]
        return completed[-1] if completed else None

    async def list_completed_of_types(
        self, traversal_ids: Sequence[TraversalId], *, node_types: Sequence[str], limit: int
    ) -> list[NodeVisit]:
        if limit <= 0:
            return []
        wanted, types = set(traversal_ids), set(node_types)
        rows = self._transaction().latest_rows(VISITS)
        found = [
            v
            for (t, _), v in rows.items()
            if t in wanted and v.node_type in types and v.status is VisitStatus.COMPLETED
        ]
        found.sort(key=lambda v: (v.ended_at, v.visit_seq), reverse=True)
        return found[:limit]

    def _visits(self, traversal_id: TraversalId) -> list[NodeVisit]:
        rows = self._transaction().latest_rows(VISITS)
        return sorted(
            (v for (t, _), v in rows.items() if t == traversal_id), key=lambda v: v.visit_seq
        )
