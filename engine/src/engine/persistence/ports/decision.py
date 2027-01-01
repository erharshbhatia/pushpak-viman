"""`DecisionRepository` (`decision`): every policy evaluation, append-only."""

from typing import Protocol

from engine.domain.decision import Decision
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import Cursor, Page


class DecisionRepository(Protocol):
    async def record(self, decision: Decision) -> None: ...

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[Decision]:
        """Decisions in `(visit_seq, decision_id)` order, at most `limit` per page."""
        ...
