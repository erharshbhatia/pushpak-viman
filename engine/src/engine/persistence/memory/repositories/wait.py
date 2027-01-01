"""Memory twin of `PostgresWaitRepository`."""

from engine.domain.traversal import TraversalId
from engine.domain.wait import TraversalWait
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists

WAITS: Collection[TraversalId, TraversalWait] = Collection("engine.traversal_wait")


class MemoryWaitRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def open(self, wait: TraversalWait) -> None:
        transaction = self._transaction()
        key = TraversalId(wait.traversal_id)
        lock_or_conflict(transaction, WAITS, key)
        rows = transaction.rows(WAITS)
        if key in rows:
            raise AlreadyExists(f"traversal {wait.traversal_id} already has an open wait")
        rows[key] = wait

    async def get_open(self, traversal_id: TraversalId) -> TraversalWait | None:
        return self._transaction().latest_rows(WAITS).get(traversal_id)

    async def close(self, traversal_id: TraversalId) -> bool:
        transaction = self._transaction()
        lock_or_conflict(transaction, WAITS, traversal_id)
        return transaction.rows(WAITS).pop(traversal_id, None) is not None
