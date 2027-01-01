from dataclasses import replace

from engine.domain.test_fixture import TestFixture
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page

type Key = tuple[str, str]
FIXTURES: Collection[Key, TestFixture] = Collection("engine.test_fixture")
INHERITANCE_LOCKS: Collection[str, bool] = Collection("engine.test_fixture#inheritance")


class MemoryTestFixtureRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def lock_inheritance(self, tenant_id: str) -> None:
        lock_or_conflict(self._transaction(), INHERITANCE_LOCKS, tenant_id)

    async def get(self, tenant_id: str, fixture_id: str) -> TestFixture | None:
        return self._transaction().latest_rows(FIXTURES).get((tenant_id, fixture_id))

    async def list_for(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[TestFixture]:
        rows = self._transaction().latest_rows(FIXTURES)
        ids = sorted(
            key
            for tenant, key in rows
            if tenant == tenant_id and (after is None or key > after.token)
        )
        items = tuple(rows[(tenant_id, key)] for key in ids[:limit])
        return Page(items=items, next_cursor=Cursor(items[-1].id) if len(ids) > limit else None)

    async def create(self, fixture: TestFixture) -> InsertResult[TestFixture]:
        transaction = self._transaction()
        key = (fixture.tenant_id, fixture.id)
        lock_or_conflict(transaction, FIXTURES, key)
        rows = transaction.rows(FIXTURES)
        if key in rows:
            return Existing(rows[key])
        rows[key] = fixture
        return Created(fixture)

    async def save(self, fixture: TestFixture, *, expected_revision: int) -> TestFixture:
        key = (fixture.tenant_id, fixture.id)
        rows, existing = self._locked(key, expected_revision)
        saved = replace(
            fixture,
            revision=existing.revision + 1,
            created_by=existing.created_by,
            origin=existing.origin,
        )
        rows[key] = saved
        return saved

    async def delete(self, tenant_id: str, fixture_id: str, *, expected_revision: int) -> None:
        key = (tenant_id, fixture_id)
        rows, _ = self._locked(key, expected_revision)
        del rows[key]

    def _locked(self, key: Key, revision: int) -> tuple[dict[Key, TestFixture], TestFixture]:
        tx = self._transaction()
        lock_or_conflict(tx, FIXTURES, key)
        rows = tx.rows(FIXTURES)
        row = rows.get(key)
        if row is None:
            raise NotFound("the test fixture was not found")
        if row.revision != revision:
            raise ConcurrencyConflict("the test fixture revision changed")
        return rows, row
