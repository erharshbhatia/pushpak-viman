"""Contract-test harness: every suite here runs once per backend, `postgres` and `memory`.

A suite for a new repository asks for `backend` and builds its unit of work with
`backend.uow_factory()` (the engine's units of work).
"""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Literal

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from engine.persistence.memory.store import MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.ports.uow import UnitOfWork
from engine.persistence.postgres.tables import metadata
from engine.persistence.postgres.uow import PostgresUnitOfWork
from tests.persistence.sample.memory.repositories.echo import MemoryEchoUnitOfWork
from tests.persistence.sample.ports.echo import EchoUnitOfWork
from tests.persistence.sample.postgres.repositories.echo import (
    PostgresEchoUnitOfWork,
    create_sample_schema,
    drop_sample_schema,
)

type BackendKind = Literal["postgres", "memory"]
BACKENDS: tuple[BackendKind, ...] = ("postgres", "memory")


@dataclass(frozen=True, slots=True)
class ContractBackend:
    """One storage backend under test. Exactly one of `engine` / `store` is set."""

    kind: BackendKind
    engine: AsyncEngine | None = None
    store: MemoryStore | None = None

    def build[U](
        self, *, postgres: Callable[[AsyncEngine], U], memory: Callable[[MemoryStore], U]
    ) -> Callable[[], U]:
        """A unit-of-work factory for this backend, from one constructor per backend."""
        if self.engine is not None:
            engine = self.engine
            return lambda: postgres(engine)
        if self.store is not None:
            store = self.store
            return lambda: memory(store)
        raise AssertionError("backend has neither engine nor store")

    def uow_factory(self) -> Callable[[], UnitOfWork]:
        return self.build(postgres=PostgresUnitOfWork, memory=MemoryUnitOfWork)


@pytest.fixture(params=BACKENDS)
async def backend(request: pytest.FixtureRequest) -> AsyncIterator[ContractBackend]:
    kind: BackendKind = request.param
    if kind == "memory":
        yield ContractBackend(kind=kind, store=MemoryStore())
        return
    engine = create_async_engine(request.getfixturevalue("postgres_url"))
    try:
        yield ContractBackend(kind=kind, engine=engine)
        await _truncate_engine_tables(engine)
    finally:
        await engine.dispose()


async def _truncate_engine_tables(engine: AsyncEngine) -> None:
    """Leave the shared test database empty for the next test (tables from tables.py)."""
    names = ", ".join(f"{t.schema}.{t.name}" for t in metadata.sorted_tables)
    if not names:
        return
    async with engine.begin() as connection:
        await connection.exec_driver_sql(f"TRUNCATE {names} RESTART IDENTITY CASCADE")


@pytest.fixture
async def echo_uow(backend: ContractBackend) -> AsyncIterator[Callable[[], EchoUnitOfWork]]:
    """Units of work that also expose the sample `echoes` repository."""
    if backend.engine is not None:
        await create_sample_schema(backend.engine)
    try:
        yield backend.build(postgres=PostgresEchoUnitOfWork, memory=MemoryEchoUnitOfWork)
    finally:
        if backend.engine is not None:
            await drop_sample_schema(backend.engine)


@pytest.fixture
def uow_factory(backend: ContractBackend) -> Callable[[], UnitOfWork]:
    """The engine's units of work for this backend."""
    return backend.uow_factory()
