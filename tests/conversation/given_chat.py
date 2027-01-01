"""The conversation harness on the given-values test graphs (`fixtures/given_graphs`), on memory and on Postgres."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.conversation.lines import LinePhraser
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness
from tests.persistence.contracts.conftest import _truncate_engine_tables

GIVEN = Path(__file__).parent / "fixtures" / "given_graphs"


@asynccontextmanager
async def given_chat(
    clock: FrozenClock,
    ids: IdGenerator,
    *,
    database_url: str | None = None,
    line_phraser: LinePhraser | None = None,
) -> AsyncIterator[ChatHarness]:
    async with chat_harness(
        clock, ids, database_url=database_url, graphs_dir=GIVEN, line_phraser=line_phraser
    ) as chat:
        yield chat


@pytest.fixture(params=["memory", "postgres"])
async def visiting(
    request: pytest.FixtureRequest, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[ChatHarness]:
    if request.param == "memory":
        async with given_chat(frozen_clock, seeded_ids) as harness:
            yield harness
        return
    url: str = request.getfixturevalue("postgres_url")
    try:
        async with given_chat(frozen_clock, seeded_ids, database_url=url) as harness:
            yield harness
    finally:
        engine = create_async_engine(url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()
