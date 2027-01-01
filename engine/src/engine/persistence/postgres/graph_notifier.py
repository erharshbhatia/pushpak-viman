"""`GraphChangeNotifier` over Postgres `LISTEN/NOTIFY` (channel `engine_graphs`, no payload).

`notify` runs `pg_notify` on a pooled connection (committed at once, so listeners in other
processes hear it). `wait` listens on one dedicated psycopg connection, opened on first use and
kept for the notifier's lifetime; a process that never waits (the CLI) never opens it.
"""

from contextlib import suppress

import psycopg
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

CHANNEL = "engine_graphs"


class PostgresGraphChangeNotifier:
    def __init__(self, engine: AsyncEngine, *, database_url: str) -> None:
        self._engine = engine
        self._dsn = (
            make_url(database_url)
            .set(drivername="postgresql")
            .render_as_string(hide_password=False)
        )
        self._listener: psycopg.AsyncConnection[tuple[object, ...]] | None = None

    async def listen(self) -> None:
        await self._listen()

    async def notify(self) -> None:
        async with self._engine.begin() as connection:
            await connection.execute(text("SELECT pg_notify(:channel, '')"), {"channel": CHANNEL})

    async def wait(self, *, timeout_s: float) -> bool:
        listener = await self._listen()
        announced = False
        try:
            async for _ in listener.notifies(timeout=timeout_s, stop_after=1):
                announced = True
            # Collapse whatever else already arrived into this one announcement.
            async for _ in listener.notifies(timeout=0.0):
                announced = True
        except (psycopg.OperationalError, psycopg.InterfaceError):
            # The server dropped the listener; forget it so the next `wait` re-LISTENs.
            await self._discard_listener()
            return False
        return announced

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
