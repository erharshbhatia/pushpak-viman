"""Memory twin of `PostgresTimerRepository`.

`claim_due` emulates `FOR UPDATE SKIP LOCKED`: it scans the latest committed timers,
locks each due one, and skips any a concurrent unit of work has locked, so two open units of
work never claim the same timer and neither fails at commit.
"""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import TraversalId
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict

TIMERS: Collection[UUID, Timer] = Collection("engine.traversal_timer")
ACTIVE_KEYS: Collection[tuple[UUID, str, TimerPurpose], None] = Collection(
    "engine.traversal_timer#active"
)
"""Lock-only: stands in for `uq_traversal_timer_active`."""


class MemoryTimerRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def schedule(self, timer: Timer) -> None:
        transaction = self._transaction()
        lock_or_conflict(
            transaction, ACTIVE_KEYS, (timer.traversal_id, timer.node_id, timer.purpose)
        )
        for row in transaction.latest_rows(TIMERS).values():
            same = (row.traversal_id, row.node_id, row.purpose) == (
                timer.traversal_id,
                timer.node_id,
                timer.purpose,
            )
            if same and row.is_live:
                raise AlreadyExists(
                    f"traversal {timer.traversal_id} already has a live {timer.purpose} timer "
                    f"for node {timer.node_id!r}"
                )
        lock_or_conflict(transaction, TIMERS, timer.timer_id)
        transaction.rows(TIMERS)[timer.timer_id] = timer

    async def get(self, timer_id: UUID) -> Timer | None:
        return self._transaction().latest_rows(TIMERS).get(timer_id)

    async def cancel_for(
        self, traversal_id: TraversalId, *, node_id: str, purpose: TimerPurpose, now: datetime
    ) -> int:
        return self._cancel(
            lambda t: (
                t.traversal_id == traversal_id and t.node_id == node_id and t.purpose is purpose
            ),
            now,
        )

    async def cancel_all(self, traversal_id: TraversalId, *, now: datetime) -> int:
        return self._cancel(lambda t: t.traversal_id == traversal_id, now)

    async def claim_due(self, *, now: datetime, limit: int) -> list[Timer]:
        transaction = self._transaction()
        candidates = sorted(
            (t for t in transaction.latest_rows(TIMERS).values() if t.is_live and t.due_at <= now),
            key=lambda t: (t.due_at, t.timer_id),
        )
        claimed: list[Timer] = []
        for candidate in candidates:
            if len(claimed) == limit:
                break
            if not transaction.try_lock_latest(TIMERS, candidate.timer_id):
                continue  # SKIP LOCKED
            latest = transaction.rows(TIMERS).get(candidate.timer_id)
            if latest is not None and latest.is_live and latest.due_at <= now:
                claimed.append(latest)
        return claimed

    async def mark_fired(self, timer_id: UUID, *, now: datetime) -> Timer:
        transaction = self._transaction()
        lock_or_conflict(transaction, TIMERS, timer_id)
        rows = transaction.rows(TIMERS)
        stored = rows.get(timer_id)
        if stored is None or not stored.is_live:
            raise ConcurrencyConflict(f"timer {timer_id} is not live")
        fired = replace(stored, fired_at=now)
        rows[timer_id] = fired
        return fired

    async def list_live(self, traversal_id: TraversalId, *, limit: int) -> list[Timer]:
        live = [
            t
            for t in self._transaction().latest_rows(TIMERS).values()
            if t.traversal_id == traversal_id and t.is_live
        ]
        live.sort(key=lambda t: (t.due_at, t.timer_id))
        return live[:limit]

    def _cancel(self, matches: Callable[[Timer], bool], now: datetime) -> int:
        transaction = self._transaction()
        cancelled = 0
        for timer in list(transaction.latest_rows(TIMERS).values()):
            if not (timer.is_live and matches(timer)):
                continue
            # A timer locked by a claiming worker is about to fire; Postgres would wait and
            # then find it fired, so it is not cancelled here either.
            if not transaction.try_lock_latest(TIMERS, timer.timer_id):
                continue
            rows = transaction.rows(TIMERS)
            latest = rows[timer.timer_id]
            if latest.is_live:
                rows[timer.timer_id] = replace(latest, cancelled_at=now)
                cancelled += 1
        return cancelled
