from dataclasses import replace

import pytest

from engine.domain.test_fixture import FixtureOrigin, TestFixture
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWorkFactory
from tests.persistence.contracts.builders import TENANT


async def test_fixture_store_updates_by_revision_and_isolates_tenant(
    uow_factory: UnitOfWorkFactory,
) -> None:
    row = TestFixture(
        id="sample",
        tenant_id=TENANT,
        base=None,
        data={"nested": {"value": True}},
        covers=("lookup.data",),
        created_by="author",
        origin=FixtureOrigin.GENERATED,
    )
    async with uow_factory() as uow:
        store = uow.test_fixtures
        assert await store.create(row) == Created(row)
        assert await store.create(row) == Existing(row)
        await uow.commit()
    async with uow_factory() as uow:
        store = uow.test_fixtures
        assert (await store.list_for(TENANT, limit=10)).items == (row,)
        assert await store.get("other", row.id) is None
        updated = await store.save(replace(row, base="packaged"), expected_revision=1)
        assert updated == replace(row, base="packaged", revision=2)
        with pytest.raises(ConcurrencyConflict):
            await store.delete(TENANT, row.id, expected_revision=1)
        await store.delete(TENANT, row.id, expected_revision=2)
        await uow.commit()
    async with uow_factory() as uow:
        assert (await uow.test_fixtures.list_for(TENANT, limit=10)).items == ()


async def test_fixture_pages_use_id_order_and_are_tenant_scoped(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        store = uow.test_fixtures
        for tenant, fixture_id in ((TENANT, "a"), (TENANT, "Z"), ("other", "ZA"), (TENANT, "b")):
            await store.create(
                TestFixture(
                    id=fixture_id,
                    tenant_id=tenant,
                    base=None,
                    data={},
                    covers=(),
                    origin=FixtureOrigin.HAND,
                    created_by="author",
                )
            )
        await uow.commit()
    async with uow_factory() as uow:
        store = uow.test_fixtures
        first = await store.list_for(TENANT, limit=1)
        assert [row.id for row in first.items] == ["Z"]
        assert first.next_cursor is not None
        second = await store.list_for(TENANT, limit=2, after=first.next_cursor)
        assert [row.id for row in second.items] == ["a", "b"]
        assert second.next_cursor is None
