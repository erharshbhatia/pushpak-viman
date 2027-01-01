"""Unit-of-work contract, run against Postgres and memory."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from engine.persistence.ports.errors import UnitOfWorkMisuse
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.conftest import ContractBackend
from tests.persistence.sample.ports.echo import EchoRecord, EchoUnitOfWork

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
type EchoUowFactory = Callable[[], EchoUnitOfWork]


def record(key: str, message: str = "hello") -> EchoRecord:
    return EchoRecord(key=key, message=message, created_at=AT)


async def stored(factory: EchoUowFactory, key: str) -> EchoRecord | None:
    async with factory() as uow:
        return await uow.echoes.get(key)


async def test_committed_write_is_visible_to_a_new_unit_of_work(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        await uow.echoes.put(record("a"))
        await uow.commit()

    assert await stored(echo_uow, "a") == record("a")


async def test_write_is_invisible_to_others_before_commit(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as writer:
        await writer.echoes.put(record("a"))
        assert await writer.echoes.get("a") == record("a")  # own writes are visible
        assert await stored(echo_uow, "a") is None
        await writer.commit()

    assert await stored(echo_uow, "a") == record("a")


async def test_leaving_without_commit_rolls_back(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        await uow.echoes.put(record("a"))

    assert await stored(echo_uow, "a") is None


async def test_exception_inside_block_rolls_back(echo_uow: EchoUowFactory) -> None:
    class Boom(Exception):
        pass

    async def write_then_fail() -> None:
        async with echo_uow() as uow:
            await uow.echoes.put(record("a"))
            raise Boom

    with pytest.raises(Boom):
        await write_then_fail()

    assert await stored(echo_uow, "a") is None


async def test_explicit_rollback_discards_changes_since_last_commit(
    echo_uow: EchoUowFactory,
) -> None:
    async with echo_uow() as uow:
        await uow.echoes.put(record("kept"))
        await uow.commit()
        await uow.echoes.put(record("dropped"))
        await uow.rollback()
        assert await uow.echoes.get("dropped") is None
        await uow.commit()

    assert await stored(echo_uow, "kept") == record("kept")
    assert await stored(echo_uow, "dropped") is None


async def test_work_continues_in_a_new_transaction_after_commit(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        await uow.echoes.put(record("first"))
        await uow.commit()
        await uow.echoes.put(record("second"))
        await uow.commit()
        await uow.echoes.put(record("uncommitted"))

    assert await stored(echo_uow, "first") is not None
    assert await stored(echo_uow, "second") is not None
    assert await stored(echo_uow, "uncommitted") is None


async def test_using_a_unit_of_work_outside_async_with_raises(echo_uow: EchoUowFactory) -> None:
    uow = echo_uow()
    with pytest.raises(UnitOfWorkMisuse):
        await uow.commit()
    with pytest.raises(UnitOfWorkMisuse):
        _ = uow.echoes


async def test_repository_used_after_the_block_closed_raises(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        repository = uow.echoes

    with pytest.raises(UnitOfWorkMisuse):
        await repository.get("a")


async def test_engine_unit_of_work_opens_and_commits(backend: ContractBackend) -> None:
    factory: Callable[[], UnitOfWork] = backend.uow_factory()
    async with factory() as uow:
        await uow.commit()


async def test_entering_an_active_unit_of_work_again_raises(echo_uow: EchoUowFactory) -> None:
    uow = echo_uow()
    async with uow:
        with pytest.raises(UnitOfWorkMisuse):
            await uow.__aenter__()
