"""Memory twin of `PostgresTurnResultRepository`."""

from uuid import UUID

from engine.domain.outcome import TurnResult
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Created, Existing, InsertResult

RESULTS: Collection[tuple[UUID, UUID], TurnResult] = Collection("engine.turn_result")


class MemoryTurnResultRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def get(self, traversal_id: TraversalId, turn_id: TurnId) -> TurnResult | None:
        return self._transaction().latest_rows(RESULTS).get((traversal_id, turn_id))

    async def put(self, result: TurnResult) -> InsertResult[TurnResult]:
        transaction = self._transaction()
        key = (result.traversal_id, result.turn_id)
        lock_or_conflict(transaction, RESULTS, key)
        rows = transaction.rows(RESULTS)
        existing = rows.get(key)
        if existing is not None:
            return Existing(existing)
        rows[key] = result
        return Created(result)
