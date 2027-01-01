"""`WakeupNotifier`: tells workers a traversal has something to do.

Postgres uses `LISTEN/NOTIFY`; the memory twin an `asyncio.Event`. Notifications are hints,
never the source of truth: workers also poll once a second (`list_deliverable`, `claim_due`,
`list_expired_walking`), so a lost notification only delays work.
"""

from typing import Protocol

from engine.domain.traversal import TraversalId


class WakeupNotifier(Protocol):
    async def notify(self, traversal_id: TraversalId) -> None:
        """Announce that `traversal_id` may be able to advance (after a signal was stored)."""
        ...

    async def wait(self, *, timeout_s: float) -> frozenset[TraversalId]:
        """Wait up to `timeout_s` for notifications; return the traversals announced since
        the last call (empty on timeout)."""
        ...

    async def close(self) -> None:
        """Stop listening and release the connection. Idempotent."""
        ...
