"""`chat`: the conversation harness on memory and on Postgres (testcontainer, truncated after)."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from tests.conversation.harness import ChatHarness, chat_harness
from tests.persistence.contracts.conftest import _truncate_engine_tables

type ChatFactory = Callable[[], AbstractAsyncContextManager[ChatHarness]]


@pytest.fixture(params=["memory", "postgres"])
async def chat(
    request: pytest.FixtureRequest, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[ChatHarness]:
    if request.param == "memory":
        async with chat_harness(frozen_clock, seeded_ids) as harness:
            yield harness
        return
    url: str = request.getfixturevalue("postgres_url")
    try:
        async with chat_harness(frozen_clock, seeded_ids, database_url=url) as harness:
            yield harness
    finally:
        engine = create_async_engine(url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()


@pytest.fixture(params=["memory", "postgres"])
async def placing(
    request: pytest.FixtureRequest, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[ChatHarness]:
    """`chat` with the placement reading on."""
    if request.param == "memory":
        async with chat_harness(frozen_clock, seeded_ids) as harness:
            yield harness
        return
    url: str = request.getfixturevalue("postgres_url")
    try:
        async with chat_harness(frozen_clock, seeded_ids, database_url=url) as harness:
            yield harness
    finally:
        engine = create_async_engine(url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()
