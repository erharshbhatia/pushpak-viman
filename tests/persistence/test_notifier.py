"""`WakeupNotifier` on both backends: notifications reach a waiting listener."""

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from engine.domain.traversal import TraversalId
from engine.persistence.memory.notifier import MemoryWakeupNotifier
from engine.persistence.ports.notifier import WakeupNotifier
from engine.persistence.postgres.notifier import PostgresWakeupNotifier

A = TraversalId(UUID("00000000-0000-7000-8000-000000000001"))
B = TraversalId(UUID("00000000-0000-7000-8000-000000000002"))


@pytest.fixture(params=["postgres", "memory"])
async def notifier(request: pytest.FixtureRequest) -> AsyncIterator[WakeupNotifier]:
    if request.param == "memory":
        yield MemoryWakeupNotifier()
        return
    url = request.getfixturevalue("postgres_url")
    engine = create_async_engine(url)
    postgres = PostgresWakeupNotifier(engine, database_url=url)
    try:
        yield postgres
    finally:
        await postgres.close()
        await engine.dispose()


async def test_wait_times_out_empty(notifier: WakeupNotifier) -> None:
    assert await notifier.wait(timeout_s=0.05) == frozenset()


async def test_notifications_are_delivered_to_the_listener(notifier: WakeupNotifier) -> None:
    await notifier.wait(timeout_s=0.01)  # start listening before anyone notifies
    waiting = asyncio.create_task(notifier.wait(timeout_s=5))
    await asyncio.sleep(0.05)
    await notifier.notify(A)
    received = await waiting
    await notifier.notify(B)
    await notifier.notify(B)
    later = await notifier.wait(timeout_s=5)
    assert received == frozenset({A})
    assert B in later


async def test_wait_reconnects_after_the_listener_connection_is_terminated(
    postgres_url: str,
) -> None:
    engine = create_async_engine(postgres_url)
    notifier = PostgresWakeupNotifier(engine, database_url=postgres_url)
    try:
        await notifier.wait(timeout_s=0.01)  # opens the listener
        async with engine.connect() as connection:
            await connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE query LIKE 'LISTEN engine_wakeup%' AND pid <> pg_backend_pid()"
                )
            )
        assert await notifier.wait(timeout_s=0.05) == frozenset()  # the drop is absorbed
        await notifier.wait(timeout_s=0.01)  # re-listens on the fresh connection
        await notifier.notify(A)
        assert await notifier.wait(timeout_s=5) == frozenset({A})
    finally:
        await notifier.close()
        await engine.dispose()
