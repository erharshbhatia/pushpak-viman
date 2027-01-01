"""`GraphChangeNotifier` on both backends: announcements reach a waiting listener."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from engine.persistence.memory.graph_notifier import MemoryGraphChangeNotifier
from engine.persistence.ports.graph_notifier import GraphChangeNotifier
from engine.persistence.postgres.graph_notifier import PostgresGraphChangeNotifier


@pytest.fixture(params=["postgres", "memory"])
async def notifier(request: pytest.FixtureRequest) -> AsyncIterator[GraphChangeNotifier]:
    if request.param == "memory":
        yield MemoryGraphChangeNotifier()
        return
    url = request.getfixturevalue("postgres_url")
    engine = create_async_engine(url)
    postgres = PostgresGraphChangeNotifier(engine, database_url=url)
    try:
        yield postgres
    finally:
        await postgres.close()
        await engine.dispose()


async def test_wait_times_out_without_an_announcement(notifier: GraphChangeNotifier) -> None:
    assert await notifier.wait(timeout_s=0.05) is False


async def test_an_announcement_reaches_the_waiting_listener(notifier: GraphChangeNotifier) -> None:
    await notifier.wait(timeout_s=0.01)  # start listening before anyone notifies
    waiting = asyncio.create_task(notifier.wait(timeout_s=5))
    await asyncio.sleep(0.05)
    await notifier.notify()

    assert await waiting is True


async def test_several_announcements_collapse_into_one(notifier: GraphChangeNotifier) -> None:
    await notifier.wait(timeout_s=0.01)
    await notifier.notify()
    await notifier.notify()
    await asyncio.sleep(0.05)

    assert await notifier.wait(timeout_s=5) is True
    assert await notifier.wait(timeout_s=0.05) is False


async def test_listening_resumes_after_close(notifier: GraphChangeNotifier) -> None:
    """The reloader closes the notifier after a fault; the next wait listens again."""
    await notifier.wait(timeout_s=0.01)
    await notifier.close()
    await notifier.close()  # idempotent
    await notifier.wait(timeout_s=0.01)
    waiting = asyncio.create_task(notifier.wait(timeout_s=5))
    await asyncio.sleep(0.05)
    await notifier.notify()

    assert await waiting is True


async def test_an_announcement_after_listen_reaches_the_first_wait(
    notifier: GraphChangeNotifier,
) -> None:
    """A process listens before its first load, so a change committed between that
    load and the first wait is not left for the next poll."""
    await notifier.listen()
    await notifier.listen()  # idempotent
    await notifier.notify()
    await asyncio.sleep(0.05)

    assert await notifier.wait(timeout_s=5) is True


async def test_wait_reconnects_after_the_listener_connection_is_terminated(
    postgres_url: str,
) -> None:
    engine = create_async_engine(postgres_url)
    notifier = PostgresGraphChangeNotifier(engine, database_url=postgres_url)
    try:
        await notifier.wait(timeout_s=0.01)
        async with engine.connect() as connection:
            await connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE query LIKE 'LISTEN engine_graphs%' AND pid <> pg_backend_pid()"
                )
            )
        assert await notifier.wait(timeout_s=0.05) is False
        await notifier.wait(timeout_s=0.01)
        await notifier.notify()
        assert await notifier.wait(timeout_s=5) is True
    finally:
        await notifier.close()
        await engine.dispose()
