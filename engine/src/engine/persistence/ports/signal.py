"""`SignalRepository` (`traversal_signal`): the traversal mailbox; buffers early signals.

Which pending signal a wait accepts is the walker's decision; the repository stores,
lists, and marks signals consumed.
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.signal import StoredSignal
from engine.domain.traversal import TraversalId
from engine.persistence.ports.results import InsertResult


class SignalRepository(Protocol):
    async def store(self, signal: StoredSignal) -> InsertResult[StoredSignal]:
        """Insert if `(traversal_id, dedupe_key)` is new (`Created`); otherwise return the
        stored signal (`Existing`) and insert nothing."""
        ...

    async def list_pending(self, traversal_id: TraversalId, *, limit: int) -> list[StoredSignal]:
        """Unconsumed signals of a traversal, oldest first."""
        ...

    async def mark_consumed(
        self, signal_id: UUID, *, visit_seq: int, now: datetime
    ) -> StoredSignal:
        """Mark a signal consumed by visit `visit_seq`. Raises `NotFound` for an unknown id and
        `ConcurrencyConflict` if it was already consumed (at most once)."""
        ...

    async def list_deliverable(self, *, limit: int) -> list[TraversalId]:
        """Traversals paused for input or a wait (`AWAITING_INPUT`, `WAITING_*`) that have
        pending signals, most recent pending signal first (the worker's poll safety net:
        fresh signals are not starved by old ones that nothing waits for yet)."""
        ...
