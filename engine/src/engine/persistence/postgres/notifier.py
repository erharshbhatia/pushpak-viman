"""`WakeupNotifier` over Postgres `LISTEN/NOTIFY` (channel `engine_wakeup`, payload = id).

`notify` runs `pg_notify` on a pooled connection (committed at once, so listeners in other
processes wake). `wait` listens on one dedicated psycopg connection, opened on first use and
kept for the notifier's lifetime. Notifications are hints: workers poll as well.
"""

from contextlib import suppress
from uuid import UUID

import psycopg
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from engine.domain.traversal import TraversalId

CHANNEL = "engine_wakeup"


class PostgresWakeupNotifier:
    def __init__(self, engine: AsyncEngine, *, database_url: str) -> None:
        self._engine = engine
        self._dsn = (
            make_url(database_url)
            .set(drivername="postgresql")
            .render_as_string(hide_password=False)
        )
        self._listener: psycopg.AsyncConnection[tuple[object, ...]] | None = None

    async def notify(self, traversal_id: TraversalId) -> None:
        async with self._engine.begin() as connection:
            await connection.execute(
                text("SELECT pg_notify(:channel, :payload)"),
                {"channel": CHANNEL, "payload": str(traversal_id)},
            )

    async def wait(self, *, timeout_s: float) -> frozenset[TraversalId]:
        listener = await self._listen()
        announced: set[TraversalId] = set()
        try:
            async for notification in listener.notifies(timeout=timeout_s, stop_after=1):
                announced.add(TraversalId(UUID(notification.payload)))
            # Drain whatever else already arrived, without waiting again.
            async for notification in listener.notifies(timeout=0.0):
                announced.add(TraversalId(UUID(notification.payload)))
        except (psycopg.OperationalError, psycopg.InterfaceError):
            # The server dropped the listener (restart, failover, idle kill). Forget it so the
            # next `wait` reconnects and re-LISTENs; the worker's poll covers what was missed.
            await self._discard_listener()
            return frozenset()
        return frozenset(announced)

    async def _discard_listener(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            with suppress(psycopg.Error):
                await listener.close()

    async def close(self) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            await listener.close()

    async def _listen(self) -> "psycopg.AsyncConnection[tuple[object, ...]]":
        if self._listener is None:
            listener = await psycopg.AsyncConnection.connect(self._dsn, autocommit=True)
            await listener.execute(f"LISTEN {CHANNEL}")
            self._listener = listener
        return self._listener
