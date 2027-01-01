import asyncio
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from engine.bootstrap import Container, build_container
from engine.domain.graph_test_suggestion import TestSuggestion
from engine.domain.test_fixture import TestFixture
from engine.persistence.ports.results import InsertResult
from engine.persistence.postgres.repositories.graph_test_suggestion import (
    PostgresGraphTestSuggestionRepository,
)
from engine.persistence.postgres.repositories.test_fixture import PostgresTestFixtureRepository
from tests.builder.api.conftest import PREFIX, BuilderApi, assert_problem
from tests.conftest import make_settings
from tests.persistence.contracts.conftest import _truncate_engine_tables


@pytest.fixture
async def container(postgres_url: str) -> AsyncIterator[Container]:
    built = build_container(make_settings(database_url=postgres_url), configure_logs=False)
    try:
        yield built
    finally:
        await built.aclose()
        engine = create_async_engine(postgres_url)
        try:
            await _truncate_engine_tables(engine)
        finally:
            await engine.dispose()


async def test_concurrent_generation_returns_the_same_suggestion(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await api.draft()).is_success
    barrier = asyncio.Barrier(4)
    create = PostgresGraphTestSuggestionRepository.create

    async def concurrent_create(
        self: PostgresGraphTestSuggestionRepository,
        suggestion: TestSuggestion,
        *,
        replace_id: UUID | None = None,
    ) -> InsertResult[TestSuggestion]:
        assert replace_id is None
        await barrier.wait()
        return await create(self, suggestion)

    monkeypatch.setattr(PostgresGraphTestSuggestionRepository, "create", concurrent_create)
    url = f"{PREFIX}/drafts/toy_survey/suggestions"
    async with asyncio.timeout(15):
        responses = await asyncio.gather(
            *(api.client.post(f"{url}:generate", json={"max_paths": 1}) for _ in range(4))
        )
    assert all(response.is_success for response in responses), [r.text for r in responses]
    listed = await api.client.get(url)
    assert listed.is_success, listed.text
    (stored,) = listed.json()
    assert all(response.json() == [stored] for response in responses)


async def test_concurrent_fixture_updates_cannot_create_a_cycle(
    api: BuilderApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"{PREFIX}/fixtures"
    for fixture_id in ("left", "right"):
        created = await api.client.post(url, json={"id": fixture_id, "data": {}})
        assert created.status_code == 201, created.text

    lock = PostgresTestFixtureRepository.lock_inheritance
    save = PostgresTestFixtureRepository.save
    arrived = asyncio.Barrier(2)
    lock_attempts = 0

    async def concurrent_lock(self: PostgresTestFixtureRepository, tenant_id: str) -> None:
        nonlocal lock_attempts
        lock_attempts += 1
        await arrived.wait()
        await lock(self, tenant_id)

    async def concurrent_save(
        self: PostgresTestFixtureRepository, fixture: TestFixture, *, expected_revision: int
    ) -> TestFixture:
        # Without inheritance locking, force both writes past validation before either saves.
        if lock_attempts == 0:
            await arrived.wait()
        return await save(self, fixture, expected_revision=expected_revision)

    monkeypatch.setattr(
        PostgresTestFixtureRepository, "lock_inheritance", concurrent_lock, raising=False
    )
    monkeypatch.setattr(PostgresTestFixtureRepository, "save", concurrent_save)
    async with asyncio.timeout(15):
        responses = await asyncio.gather(
            *(
                api.client.put(
                    f"{url}/{fixture_id}",
                    json={"base": base, "data": {}},
                    headers={"If-Match": '"1"'},
                )
                for fixture_id, base in (("left", "right"), ("right", "left"))
            )
        )
    assert sorted(response.status_code for response in responses) == [200, 422]
    rejected = next(response for response in responses if response.status_code == 422)
    assert "cyclic fixture base" in assert_problem(rejected, 422, "INVALID")["detail"]
