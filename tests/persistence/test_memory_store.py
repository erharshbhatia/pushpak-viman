"""Memory unit of work: snapshot isolation and first-committer-wins conflicts."""

import pytest

from engine.persistence.memory.store import Collection, MemoryStore
from engine.persistence.memory.uow import MemoryUnitOfWork
from engine.persistence.ports.errors import ConcurrencyConflict, UnitOfWorkMisuse

ITEMS: Collection[str, str] = Collection("items")


def rows_of(uow: MemoryUnitOfWork) -> dict[str, str]:
    return uow._require_transaction().rows(ITEMS)


async def test_conflicting_row_writes_fail_the_second_commit() -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as first, MemoryUnitOfWork(store) as second:
        rows_of(first)["k"] = "first"
        rows_of(second)["k"] = "second"
        await first.commit()
        with pytest.raises(ConcurrencyConflict):
            await second.commit()
        assert rows_of(second) == {"k": "first"}  # conflicting writes discarded; fresh snapshot
        await second.commit()  # nothing left to conflict

    async with MemoryUnitOfWork(store) as reader:
        assert rows_of(reader) == {"k": "first"}


async def test_writes_to_different_rows_both_commit() -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as first, MemoryUnitOfWork(store) as second:
        rows_of(first)["a"] = "1"
        rows_of(second)["b"] = "2"
        await first.commit()
        await second.commit()

    async with MemoryUnitOfWork(store) as reader:
        assert rows_of(reader) == {"a": "1", "b": "2"}


async def test_snapshot_does_not_see_later_commits_until_it_restarts() -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as reader:
        assert rows_of(reader) == {}
        async with MemoryUnitOfWork(store) as writer:
            rows_of(writer)["a"] = "1"
            await writer.commit()
        assert rows_of(reader) == {}
        await reader.rollback()
        assert rows_of(reader) == {"a": "1"}


async def test_delete_is_applied_on_commit() -> None:
    store = MemoryStore()
    async with MemoryUnitOfWork(store) as uow:
        rows_of(uow)["a"] = "1"
        await uow.commit()
        del rows_of(uow)["a"]
        await uow.commit()
        assert rows_of(uow) == {}


async def test_entering_an_active_unit_of_work_again_raises() -> None:
    uow = MemoryUnitOfWork(MemoryStore())
    async with uow:
        with pytest.raises(UnitOfWorkMisuse):
            await uow.__aenter__()
