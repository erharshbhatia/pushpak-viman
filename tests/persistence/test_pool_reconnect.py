"""The pool survives the server dropping its connections.

`pool_pre_ping` is off by default, so a pooled connection the server closed (restart,
failover, `pg_terminate_backend`) is only discovered on its next use. SQLAlchemy then
invalidates it and every connection pooled before it, so at most the first use per process
fails and the engine is never left broken.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from engine.persistence.postgres.db import PostgresDatabase, create_engine
from engine.persistence.postgres.uow import PostgresUnitOfWork
from engine.settings import DatabaseSettings

APP_NAME = "p12_s3_pool_test"
POOL_SIZE = 3


def _tagged(url: str, tag: str) -> str:
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}application_name={tag}"


async def _terminate_backends(admin_url: str, tag: str) -> int:
    """Kill every server backend the engine under test holds (as a restart would)."""
    admin = create_async_engine(admin_url)
    try:
        async with admin.connect() as connection:
            result = await connection.execute(
                text(
                    "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity "
                    "WHERE application_name = :tag"
                ),
                {"tag": tag},
            )
            return int(result.scalar_one())
    finally:
        await admin.dispose()


async def _fill_pool(db: PostgresDatabase) -> None:
    """Check out `POOL_SIZE` connections at once so the pool holds that many."""
    connections = [await db.engine.connect() for _ in range(POOL_SIZE)]
    for connection in connections:
        await connection.execute(text("SELECT 1"))
    for connection in connections:
        await connection.close()


async def _read_through_a_unit_of_work(db: PostgresDatabase) -> None:
    async with PostgresUnitOfWork(db.engine) as uow:
        await uow.active_graphs.get("t", "no-such-graph")


@dataclass(frozen=True)
class Pooled:
    db: PostgresDatabase
    tag: str
    pre_ping: bool


@pytest.fixture(params=[False, True], ids=["pre_ping_off", "pre_ping_on"])
async def pooled(request: pytest.FixtureRequest, postgres_url: str) -> AsyncIterator[Pooled]:
    pre_ping: bool = request.param
    tag = f"{APP_NAME}_{pre_ping}"
    settings = DatabaseSettings(
        url=_tagged(postgres_url, tag), pool_size=POOL_SIZE, pool_pre_ping=pre_ping
    )
    db = PostgresDatabase(create_engine(settings))
    try:
        yield Pooled(db=db, tag=tag, pre_ping=pre_ping)
    finally:
        await db.close()


async def test_terminated_connections_break_at_most_the_first_use(
    pooled: Pooled, postgres_url: str
) -> None:
    database, pre_ping = pooled.db, pooled.pre_ping
    await _fill_pool(database)
    assert await _terminate_backends(postgres_url, pooled.tag) == POOL_SIZE

    errors: list[DBAPIError] = []
    for _ in range(POOL_SIZE + 2):
        try:
            await _read_through_a_unit_of_work(database)
        except DBAPIError as error:
            errors.append(error)

    assert all(error.connection_invalidated for error in errors)
    failures = len(errors)

    # Pre-ping hides the drop entirely; without it only the first use fails, because the
    # disconnect invalidates every connection pooled before it.
    assert failures == (0 if pre_ping else 1)
    await database.ping()


async def test_pool_recycle_is_passed_to_the_pool(postgres_url: str) -> None:
    db = PostgresDatabase(create_engine(DatabaseSettings(url=postgres_url, pool_recycle_s=42)))
    try:
        assert db.engine.pool._recycle == 42  # no public accessor
        assert db.engine.pool._pre_ping is False  # the default
    finally:
        await db.close()
