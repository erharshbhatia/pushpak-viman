"""Postgres keyset pages over graph ids sort and compare in byte order (`COLLATE "C"`).

The contract suites prove the order both backends return, but the test image
(`postgres:16-alpine`, musl) already sorts text bytewise, so they cannot catch a missing
collation. This test checks the statements themselves: a glibc or ICU database collation
would otherwise page differently from the memory twins (for example `a_b` before `a0`).
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine

from engine.persistence.ports.results import Cursor, Page
from engine.persistence.ports.uow import UnitOfWork
from engine.persistence.postgres.uow import PostgresUnitOfWork
from tests.persistence.contracts.builders import TENANT

type Listing = Callable[[UnitOfWork], Awaitable[Page[Any]]]
type Captured = tuple[Callable[[], UnitOfWork], list[str]]

LISTINGS: dict[str, Listing] = {
    "list_drafts": lambda uow: uow.graph_drafts.list_drafts(TENANT, limit=2, after=Cursor("a")),
    "list_active": lambda uow: uow.active_graphs.list_active(TENANT, limit=2, after=Cursor("a")),
    "list_published": lambda uow: uow.graphs.list_published(TENANT, limit=2, after=Cursor("a@1")),
    "list_resolvable": lambda uow: uow.graphs.list_resolvable(TENANT, limit=2, after=Cursor("a@1")),
    "list_resolvable_refs": lambda uow: uow.graphs.list_resolvable_refs(
        TENANT, limit=2, after=Cursor("a@1")
    ),
}


@pytest.fixture
async def statements(postgres_url: str) -> AsyncIterator[Captured]:
    engine = create_async_engine(postgres_url)
    captured: list[str] = []

    def capture(*args: Any) -> None:
        captured.append(args[2])  # (conn, cursor, statement, parameters, context, many)

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        yield (lambda: PostgresUnitOfWork(engine)), captured
    finally:
        await engine.dispose()


@pytest.mark.parametrize("name", sorted(LISTINGS))
async def test_keyset_order_and_comparison_use_byte_order(name: str, statements: Captured) -> None:
    factory, captured = statements
    async with factory() as uow:
        await LISTINGS[name](uow)
    select = next(s for s in captured if s.lstrip().upper().startswith("SELECT"))
    where, _, order = select.partition("ORDER BY")
    assert 'COLLATE "C"' in order, select
    assert 'COLLATE "C"' in where, select
