from dataclasses import dataclass, replace
from datetime import datetime

from engine.domain.conversation import ConversationId
from engine.domain.prefetch import PrefetchSnapshot
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection, MemoryTransaction
from engine.persistence.ports.errors import ConcurrencyConflict


@dataclass(frozen=True, slots=True)
class _Row:
    snapshot: PrefetchSnapshot | None = None
    invalidated: frozenset[str] = frozenset()


ROWS = Collection[ConversationId, _Row]("prefetch_snapshot")


class MemoryPrefetchRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def load(
        self, conversation_id: ConversationId, *, now: datetime
    ) -> PrefetchSnapshot | None:
        row = self._transaction().latest_rows(ROWS).get(conversation_id)
        if row is None or row.snapshot is None or now >= row.snapshot.expires_at:
            return None
        return row.snapshot

    async def save(self, conversation_id: ConversationId, snapshot: PrefetchSnapshot) -> None:
        transaction, row = self._for_update(conversation_id)
        if row.snapshot is None or snapshot.fetched_at >= row.snapshot.fetched_at:
            transaction.rows(ROWS)[conversation_id] = replace(
                row, snapshot=_without_sections(snapshot, row.invalidated)
            )

    async def invalidate(self, conversation_id: ConversationId, sections: frozenset[str]) -> None:
        transaction, row = self._for_update(conversation_id)
        transaction.rows(ROWS)[conversation_id] = _Row(
            snapshot=_without_sections(row.snapshot, sections)
            if row.snapshot is not None
            else None,
            invalidated=row.invalidated | sections,
        )

    def _for_update(self, conversation_id: ConversationId) -> tuple[MemoryTransaction, _Row]:
        transaction = self._transaction()
        if not transaction.try_lock_latest(ROWS, conversation_id):
            raise ConcurrencyConflict(f"prefetch snapshot {conversation_id} is locked")
        return transaction, transaction.rows(ROWS).get(conversation_id, _Row())


def _without_sections(snapshot: PrefetchSnapshot, sections: frozenset[str]) -> PrefetchSnapshot:
    return replace(
        snapshot, sections={k: v for k, v in snapshot.sections.items() if k not in sections}
    )
