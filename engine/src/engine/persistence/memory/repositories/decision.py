"""Memory twin of `PostgresDecisionRepository`."""

from uuid import UUID

from engine.domain.decision import Decision
from engine.domain.traversal import TraversalId
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Cursor, Page

DECISIONS: Collection[UUID, Decision] = Collection("engine.decision")


class MemoryDecisionRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def record(self, decision: Decision) -> None:
        self._transaction().rows(DECISIONS)[decision.decision_id] = decision

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[Decision]:
        position: tuple[int, UUID] | None = None
        if after is not None:
            seq, _, decision_id = after.token.partition(":")
            position = (int(seq), UUID(decision_id))
        decisions = sorted(
            (
                d
                for d in self._transaction().latest_rows(DECISIONS).values()
                if d.traversal_id == traversal_id
                and (position is None or (d.visit_seq, d.decision_id) > position)
            ),
            key=lambda d: (d.visit_seq, d.decision_id),
        )
        items = tuple(decisions[:limit])
        last = items[-1] if items else None
        cursor = (
            Cursor(f"{last.visit_seq}:{last.decision_id}")
            if last is not None and len(decisions) > limit
            else None
        )
        return Page(items=items, next_cursor=cursor)
