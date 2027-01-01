"""Contract suite: `ActiveGraphRepository` (both backends): one pointer per graph id, only to
a stored PUBLISHED version, exclusive with a concurrent retire."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta

import pytest

from engine.domain.graph_record import ActiveVersion
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, published_graph

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=5)


def pointer(graph_id: str, version: int, *, at: datetime = AT, by: str = "ops") -> ActiveVersion:
    return ActiveVersion(
        tenant_id=TENANT, graph_id=graph_id, version=version, activated_at=at, activated_by=by
    )


async def test_set_then_get_and_move_the_pointer(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        await uow.graphs.publish(published_graph(version=2))
        assert await uow.active_graphs.get(TENANT, "survey") is None
        assert await uow.active_graphs.set(TENANT, "survey", 1, now=AT, by="ops") == pointer(
            "survey", 1
        )
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.active_graphs.get(TENANT, "survey") == pointer("survey", 1)
        await uow.active_graphs.set(TENANT, "survey", 2, now=LATER, by="bob")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.active_graphs.get(TENANT, "survey") == pointer(
            "survey", 2, at=LATER, by="bob"
        )


async def test_set_refuses_a_version_that_was_never_stored(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        with pytest.raises(NotFound):
            await uow.active_graphs.set(TENANT, "survey", 2, now=AT, by="ops")
        # The caller's transaction stays usable after the refusal.
        await uow.active_graphs.set(TENANT, "survey", 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.active_graphs.get(TENANT, "survey") == pointer("survey", 1)


async def test_list_active_pages_by_graph_id(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        for graph_id in ("c", "a", "b"):
            await uow.graphs.publish(published_graph(graph_id))
            await uow.active_graphs.set(TENANT, graph_id, 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.active_graphs.list_active(TENANT, limit=2)
        second = await uow.active_graphs.list_active(TENANT, limit=2, after=first.next_cursor)
        other = await uow.active_graphs.list_active("other-tenant", limit=2)
    assert [p.graph_id for p in first.items] == ["a", "b"]
    assert [p.graph_id for p in second.items] == ["c"]
    assert second.next_cursor is None
    assert other.items == ()


async def test_set_refuses_a_retired_version(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        await uow.graphs.retire(TENANT, "survey", 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(ConcurrencyConflict):
            await uow.active_graphs.set(TENANT, "survey", 1, now=AT, by="ops")
        assert await uow.active_graphs.get(TENANT, "survey") is None


async def test_set_behind_an_uncommitted_retire_sees_it_retired(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        await uow.commit()
    async with uow_factory() as retiring, uow_factory() as setting:
        await retiring.graphs.retire(TENANT, "survey", 1, now=AT, by="ops")
        # Postgres: the share lock waits for the retire to commit, then sees RETIRED.
        # Memory: the locked row is reported as a conflict straight away.
        racing = asyncio.create_task(setting.active_graphs.set(TENANT, "survey", 1, now=AT, by="b"))
        await asyncio.sleep(0.2)
        await retiring.commit()
        with pytest.raises(ConcurrencyConflict):
            await racing
    async with uow_factory() as uow:
        assert await uow.active_graphs.get(TENANT, "survey") is None


async def test_set_then_retire_in_a_later_unit_of_work(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        await uow.active_graphs.set(TENANT, "survey", 1, now=AT, by="ops")
        await uow.commit()
    # The repository does not guard the active version; the caller reads the pointer after
    # `retire` in the same unit of work and refuses (GraphRepository.retire docstring).
    async with uow_factory() as uow:
        retired = await uow.graphs.retire(TENANT, "survey", 1, now=LATER, by="ops")
        still_active = await uow.active_graphs.get(TENANT, "survey")
    assert retired.retired_at == LATER
    assert still_active == pointer("survey", 1)
    async with uow_factory() as uow:
        stored = await uow.graphs.get(TENANT, "survey", 1)
    assert stored is not None
    assert stored.retired_at is None  # rolled back: the unit of work never committed


async def test_list_active_pages_in_code_point_order(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        for graph_id in ("a_b", "a0", "a"):
            await uow.graphs.publish(published_graph(graph_id))
            await uow.active_graphs.set(TENANT, graph_id, 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        first = await uow.active_graphs.list_active(TENANT, limit=2)
        second = await uow.active_graphs.list_active(TENANT, limit=2, after=first.next_cursor)
    # "0" (0x30) sorts before "_" (0x5F); en_US.UTF-8 would put "a_b" first.
    assert [p.graph_id for p in first.items] == ["a", "a0"]
    assert [p.graph_id for p in second.items] == ["a_b"]


async def test_lock_active_set_serializes_one_tenant(uow_factory: Factory, backend: object) -> None:
    """Activations of one tenant take this lock before reading the pointers, so two
    of them never check intents against the same stale set. Postgres waits for the holder;
    the memory twin reports a conflict instead. Other tenants are not blocked."""
    from tests.persistence.contracts.conftest import ContractBackend

    assert isinstance(backend, ContractBackend)
    async with uow_factory() as holder:
        await holder.active_graphs.lock_active_set(TENANT)
        async with uow_factory() as other:
            await other.active_graphs.lock_active_set("other-tenant")
            await other.commit()
        async with uow_factory() as waiter:
            if backend.kind == "memory":
                with pytest.raises(ConcurrencyConflict):
                    await waiter.active_graphs.lock_active_set(TENANT)
            else:
                waiting = asyncio.create_task(waiter.active_graphs.lock_active_set(TENANT))
                await asyncio.sleep(0.2)
                assert not waiting.done()
                await holder.commit()
                await asyncio.wait_for(waiting, timeout=5)
    async with uow_factory() as after:
        await after.active_graphs.lock_active_set(TENANT)


async def test_clear_removes_the_pointer_and_returns_it(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        await uow.graphs.publish(published_graph("other"))
        await uow.active_graphs.set(TENANT, "survey", 1, now=AT, by="ops")
        await uow.active_graphs.set(TENANT, "other", 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.active_graphs.clear(TENANT, "survey") == pointer("survey", 1)
        assert await uow.active_graphs.get(TENANT, "survey") is None
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.active_graphs.get(TENANT, "survey") is None
        assert await uow.active_graphs.get(TENANT, "other") == pointer("other", 1)
        listed = await uow.active_graphs.list_active(TENANT, limit=10)
        # The version stays stored and can be activated again.
        assert await uow.graphs.get(TENANT, "survey", 1) is not None
        await uow.active_graphs.set(TENANT, "survey", 1, now=LATER, by="bob")
        await uow.commit()
    assert [p.graph_id for p in listed.items] == ["other"]


async def test_clear_without_a_pointer_returns_none(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        assert await uow.active_graphs.clear(TENANT, "survey") is None
        assert await uow.active_graphs.clear("other-tenant", "survey") is None
        await uow.commit()


async def test_clear_rolls_back_without_commit(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        await uow.graphs.publish(published_graph(version=1))
        await uow.active_graphs.set(TENANT, "survey", 1, now=AT, by="ops")
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.active_graphs.clear(TENANT, "survey") is not None
    async with uow_factory() as uow:
        assert await uow.active_graphs.get(TENANT, "survey") == pointer("survey", 1)
