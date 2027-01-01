"""`WakeupNotifier` for one process: an `asyncio.Event` plus the set of announced ids."""

import asyncio

from engine.domain.traversal import TraversalId


class MemoryWakeupNotifier:
    def __init__(self) -> None:
        self._pending: set[TraversalId] = set()
        self._event = asyncio.Event()

    async def notify(self, traversal_id: TraversalId) -> None:
        self._pending.add(traversal_id)
        self._event.set()

    async def wait(self, *, timeout_s: float) -> frozenset[TraversalId]:
        if not self._pending:
            try:
                await asyncio.wait_for(self._event.wait(), timeout=timeout_s)
            except TimeoutError:
                return frozenset()
        announced = frozenset(self._pending)
        self._pending.clear()
        self._event.clear()
        return announced

    async def close(self) -> None:
        return None
