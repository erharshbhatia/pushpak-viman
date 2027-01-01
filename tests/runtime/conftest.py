"""Runtime fixtures: `runtime_backend` runs a test on memory and on Postgres (testcontainer,
migrated; engine tables truncated afterwards)."""

from collections.abc import AsyncIterator, Mapping
from contextlib import AbstractAsyncContextManager
from pathlib import Path
from typing import Literal, Protocol

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.traversal_notice import TraversalNoticeHook
from engine.nodes.registry import ExecutorRegistry
from engine.persistence.memory.store import MemoryStore
from engine.runtime.port import MessagePhraser
from tests.persistence.contracts.conftest import _truncate_engine_tables
from tests.runtime.harness import TOY, Harness, harness

type BackendName = Literal["memory", "postgres"]


class HarnessFactory(Protocol):
    def __call__(
        self,
        *,
        graphs_dir: Path = ...,
        executors: ExecutorRegistry | None = ...,
        owner: str = ...,
        runtime: Mapping[str, object] | None = ...,
        message_phraser: MessagePhraser | None = ...,
        traversal_notice: TraversalNoticeHook | None = ...,
    ) -> AbstractAsyncContextManager[Harness]: ...


@pytest.fixture(params=["memory", "postgres"])
async def make_harness(
    request: pytest.FixtureRequest, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> AsyncIterator[HarnessFactory]:
    """Builds harnesses on one backend; several harnesses share the store or database, like
    several worker processes (pass a different `owner`)."""
    kind: BackendName = request.param
    if kind == "memory":
        store = MemoryStore()

        def memory_factory(
            *,
            graphs_dir: Path = TOY,
            executors: ExecutorRegistry | None = None,
            owner: str = "worker-a",
            runtime: Mapping[str, object] | None = None,
            message_phraser: MessagePhraser | None = None,
            traversal_notice: TraversalNoticeHook | None = None,
        ) -> AbstractAsyncContextManager[Harness]:
            return harness(
                frozen_clock,
                seeded_ids,
                backend="memory",
                store=store,
                graphs_dir=graphs_dir,
                executors=executors,
                owner=owner,
                runtime=runtime,
                message_phraser=message_phraser,
                traversal_notice=traversal_notice,
            )

        yield memory_factory
        return
    url: str = request.getfixturevalue("postgres_url")

    def postgres_factory(
        *,
        graphs_dir: Path = TOY,
        executors: ExecutorRegistry | None = None,
        owner: str = "worker-a",
        runtime: Mapping[str, object] | None = None,
        message_phraser: MessagePhraser | None = None,
        traversal_notice: TraversalNoticeHook | None = None,
    ) -> AbstractAsyncContextManager[Harness]:
        return harness(
            frozen_clock,
            seeded_ids,
            backend="postgres",
            database_url=url,
            graphs_dir=graphs_dir,
            executors=executors,
            owner=owner,
            runtime=runtime,
            message_phraser=message_phraser,
            traversal_notice=traversal_notice,
        )

    try:
        yield postgres_factory
    finally:
        engine = create_async_engine(url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()
