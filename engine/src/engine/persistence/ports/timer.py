"""`TimerRepository` (`traversal_timer`): durable timers claimed with `SKIP LOCKED`."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import TraversalId


class TimerRepository(Protocol):
    async def schedule(self, timer: Timer) -> None:
        """Insert a live timer. Raises `AlreadyExists` if `(traversal_id, node_id, purpose)`
        already has a live timer (`uq_traversal_timer_active`)."""
        ...

    async def get(self, timer_id: UUID) -> Timer | None: ...

    async def cancel_for(
        self, traversal_id: TraversalId, *, node_id: str, purpose: TimerPurpose, now: datetime
    ) -> int:
        """Cancel the live timer of `(node_id, purpose)`; returns how many were cancelled.
        A timer already claimed and fired stays fired (its signal is ignored by the walker)."""
        ...

    async def cancel_all(self, traversal_id: TraversalId, *, now: datetime) -> int:
        """Cancel every live timer of the traversal (it ended or was cancelled)."""
        ...

    async def claim_due(self, *, now: datetime, limit: int) -> list[Timer]:
        """Live timers with `due_at <= now`, earliest first, locked for this unit of work.

        `FOR UPDATE SKIP LOCKED`: a timer claimed by a concurrent unit of work is skipped
        until that one commits or rolls back, so each due timer is claimed by one worker.
        """
        ...

    async def mark_fired(self, timer_id: UUID, *, now: datetime) -> Timer:
        """Set `fired_at`. Raises `ConcurrencyConflict` if the timer is not live."""
        ...

    async def list_live(self, traversal_id: TraversalId, *, limit: int) -> list[Timer]:
        """Live timers of a traversal, earliest first."""
        ...
