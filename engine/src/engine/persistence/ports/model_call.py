"""`ModelCallRepository` (`model_call`): the model-call audit, append-only."""

from typing import Protocol

from engine.domain.model_call import ModelCall
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import Cursor, Page


class ModelCallRepository(Protocol):
    async def record(self, call: ModelCall) -> None:
        """Append one audit row. Ids are unique (UUIDv7); a repeated id is a bug and fails."""
        ...

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[ModelCall]:
        """Calls of one traversal in `(visit_seq, model_call_id)` order (a call without a
        visit sorts first), at most `limit` per page."""
        ...
