"""`NodeVisitRepository` (`node_visit`): the append-only visit log."""

from collections.abc import Sequence
from typing import Protocol

from engine.domain.traversal import TraversalId
from engine.domain.visit import NodeVisit
from engine.persistence.ports.results import Cursor, Page


class NodeVisitRepository(Protocol):
    async def append(self, visit: NodeVisit) -> None:
        """Record a visit. Raises `AlreadyExists` if `(traversal_id, visit_seq)` is taken: a
        visit is never recorded twice."""
        ...

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[NodeVisit]:
        """Visits in `visit_seq` order, at most `limit` per page."""
        ...

    async def last_completed(self, traversal_id: TraversalId) -> NodeVisit | None:
        """The latest visit with status `COMPLETED`."""
        ...

    async def list_completed_of_types(
        self, traversal_ids: Sequence[TraversalId], *, node_types: Sequence[str], limit: int
    ) -> list[NodeVisit]:
        """`COMPLETED` visits of these traversals whose node type is one of `node_types`,
        newest first (`ended_at`, then `visit_seq`, descending), at most `limit` (values the
        customer gave earlier in a conversation)."""
        ...
