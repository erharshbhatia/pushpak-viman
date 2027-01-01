"""Memory twin of `PostgresSignalRepository`."""

from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.signal import SignalKind, StoredSignal
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.wait import TraversalWait, WaitKind
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.repositories.traversal import TRAVERSALS
from engine.persistence.memory.repositories.wait import WAITS
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

type SignalKey = tuple[TraversalId, str]
SIGNALS: Collection[SignalKey, StoredSignal] = Collection("engine.traversal_signal")

PAUSED = frozenset(
    {
        TraversalStatus.AWAITING_INPUT,
        TraversalStatus.WAITING_EVENT,
        TraversalStatus.WAITING_TIMER,
        TraversalStatus.WAITING_HUMAN,
    }
)


class MemorySignalRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def store(self, signal: StoredSignal) -> InsertResult[StoredSignal]:
        transaction = self._transaction()
        key = (TraversalId(signal.traversal_id), signal.signal.dedupe_key)
        lock_or_conflict(transaction, SIGNALS, key)
        rows = transaction.rows(SIGNALS)
        existing = rows.get(key)
        if existing is not None:
            return Existing(existing)
        rows[key] = signal
        return Created(signal)

    async def list_pending(self, traversal_id: TraversalId, *, limit: int) -> list[StoredSignal]:
        pending = [
            s
            for (t, _), s in self._transaction().latest_rows(SIGNALS).items()
            if t == traversal_id and s.is_pending
        ]
        pending.sort(key=lambda s: (s.received_at, s.signal_id))
        return pending[:limit]

    async def mark_consumed(
        self, signal_id: UUID, *, visit_seq: int, now: datetime
    ) -> StoredSignal:
        transaction = self._transaction()
        key = next(
            (k for k, s in transaction.latest_rows(SIGNALS).items() if s.signal_id == signal_id),
            None,
        )
        if key is None:
            raise NotFound(f"signal {signal_id} does not exist")
        lock_or_conflict(transaction, SIGNALS, key)
        rows = transaction.rows(SIGNALS)
        stored = rows[key]
        if not stored.is_pending:
            raise ConcurrencyConflict(f"signal {signal_id} was already consumed")
        consumed = replace(stored, consumed_at=now, consumed_visit_seq=visit_seq)
        rows[key] = consumed
        return consumed

    async def list_deliverable(self, *, limit: int) -> list[TraversalId]:
        transaction = self._transaction()
        traversals = transaction.latest_rows(TRAVERSALS)
        waits = transaction.latest_rows(WAITS)
        newest: dict[TraversalId, datetime] = {}
        for (traversal_id, _), signal in transaction.latest_rows(SIGNALS).items():
            traversal = traversals.get(traversal_id)
            if not signal.is_pending or traversal is None or traversal.status not in PAUSED:
                continue
            awaiting_input = traversal.status is TraversalStatus.AWAITING_INPUT
            if not _takes_now(signal, waits.get(traversal_id), awaiting_input=awaiting_input):
                continue
            if traversal_id not in newest or signal.received_at > newest[traversal_id]:
                newest[traversal_id] = signal.received_at
        ordered = sorted(newest, key=lambda t: (-newest[t].timestamp(), t))
        return ordered[:limit]


def _takes_now(stored: StoredSignal, wait: TraversalWait | None, *, awaiting_input: bool) -> bool:
    """Whether the pause can take the signal now (mirrors the SQL of the Postgres twin and
    `runtime.matching`): a timer signal always (a stale one is retired by the wake), the rest
    only through the open wait; never while a question is pending."""
    signal = stored.signal
    if signal.kind is SignalKind.TIMER_FIRED:
        return True
    if awaiting_input or wait is None:
        return False
    if signal.kind is SignalKind.AGENT_RELEASE:
        return wait.kind is WaitKind.HUMAN
    if wait.kind is not WaitKind.EVENT:
        return False
    keys = (signal.correlation_key, wait.event_key)
    if None not in keys and keys[0] != keys[1]:
        return False
    if signal.kind is SignalKind.EVENT:
        return signal.source == wait.event_source
    return signal.kind is SignalKind.HINT and signal.source in wait.hint_sources
