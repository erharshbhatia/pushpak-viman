"""`GraphChangeNotifier`: tells every process that stored graphs changed.

Sent after a commit that adds a published version, moves an active pointer or retires a
version (import, activate, retire, publish). Postgres uses `LISTEN/NOTIFY` on channel
`engine_graphs`; the memory twin an `asyncio.Event`. Notifications are hints, never the source
of truth: every process also reloads every `RE_BUILDER__RELOAD_POLL_S`, so a lost notification
only delays the reload.
"""

from typing import Protocol


class GraphChangeNotifier(Protocol):
    async def listen(self) -> None:
        """Start listening now, so an announcement sent from here on reaches the next `wait`
        even if it comes before that wait. A process calls it before its first load; `wait`
        also starts listening if needed. Idempotent."""
        ...

    async def notify(self) -> None:
        """Announce that stored graphs or active pointers changed. Call after the commit."""
        ...

    async def wait(self, *, timeout_s: float) -> bool:
        """Wait up to `timeout_s` for an announcement; True if at least one arrived since the
        last call (several collapse into one), False on timeout."""
        ...

    async def close(self) -> None:
        """Stop listening and release the connection. Idempotent."""
        ...
