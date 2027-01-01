from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.test_fixture import TestFixture
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from engine.persistence.postgres.collation import BYTE_ORDER
from engine.persistence.postgres.mappers.test_fixture import fixture_from_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import test_fixture as table


class PostgresTestFixtureRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def lock_inheritance(self, tenant_id: str) -> None:
        name = f"test_fixture_inheritance:{tenant_id}"
        await self._connection().execute(select(func.pg_advisory_xact_lock(func.hashtext(name))))

    async def get(self, tenant_id: str, fixture_id: str) -> TestFixture | None:
        result = await self._connection().execute(
            select(table).where(table.c.tenant_id == tenant_id, table.c.id == fixture_id)
        )
        row = result.first()
        return fixture_from_row(row._mapping) if row is not None else None

    async def list_for(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[TestFixture]:
        fixture_id = table.c.id.collate(BYTE_ORDER)
        query = (
            select(table)
            .where(table.c.tenant_id == tenant_id)
            .order_by(fixture_id)
            .limit(limit + 1)
        )
        if after is not None:
            query = query.where(fixture_id > after.token)
        rows = (await self._connection().execute(query)).all()
        items = tuple(fixture_from_row(row._mapping) for row in rows[:limit])
        return Page(items=items, next_cursor=Cursor(items[-1].id) if len(rows) > limit else None)

    async def create(self, fixture: TestFixture) -> InsertResult[TestFixture]:
        result = await self._connection().execute(
            insert(table)
            .values(
                tenant_id=fixture.tenant_id,
                id=fixture.id,
                base=fixture.base,
                data=dict(fixture.data),
                covers=list(fixture.covers),
                origin=fixture.origin.value,
                created_by=fixture.created_by,
                revision=fixture.revision,
            )
            .on_conflict_do_nothing()
            .returning(table.c.id)
        )
        if result.first() is not None:
            return Created(fixture)
        existing = await self.get(fixture.tenant_id, fixture.id)
        if existing is None:
            raise ConcurrencyConflict("test fixture changed concurrently")
        return Existing(existing)

    async def save(self, fixture: TestFixture, *, expected_revision: int) -> TestFixture:
        result = await self._connection().execute(
            update(table)
            .where(
                table.c.tenant_id == fixture.tenant_id,
                table.c.id == fixture.id,
                table.c.revision == expected_revision,
            )
            .values(
                base=fixture.base,
                data=dict(fixture.data),
                covers=list(fixture.covers),
                revision=expected_revision + 1,
            )
            .returning(table)
        )
        row = result.first()
        if row is None:
            await self._raise_conflict(fixture.tenant_id, fixture.id)
        assert row is not None
        return fixture_from_row(row._mapping)

    async def delete(self, tenant_id: str, fixture_id: str, *, expected_revision: int) -> None:
        result = await self._connection().execute(
            delete(table)
            .where(
                table.c.tenant_id == tenant_id,
                table.c.id == fixture_id,
                table.c.revision == expected_revision,
            )
            .returning(table.c.id)
        )
        if result.first() is None:
            await self._raise_conflict(tenant_id, fixture_id)

    async def _raise_conflict(self, tenant_id: str, fixture_id: str) -> None:
        if await self.get(tenant_id, fixture_id) is None:
            raise NotFound("the test fixture was not found")
        raise ConcurrencyConflict("the test fixture revision changed")
