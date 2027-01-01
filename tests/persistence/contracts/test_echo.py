"""Contract suite for the sample `EchoRepository` (both backends): duplicates and pages."""

from collections.abc import Callable
from datetime import UTC, datetime

from engine.persistence.ports.results import Created, Existing
from tests.persistence.sample.ports.echo import EchoRecord, EchoUnitOfWork

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
type EchoUowFactory = Callable[[], EchoUnitOfWork]


def record(key: str, message: str = "hello") -> EchoRecord:
    return EchoRecord(key=key, message=message, created_at=AT)


async def test_put_new_key_returns_created(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        assert await uow.echoes.put(record("a")) == Created(record("a"))


async def test_put_duplicate_key_returns_existing_with_the_stored_row(
    echo_uow: EchoUowFactory,
) -> None:
    async with echo_uow() as uow:
        await uow.echoes.put(record("a", "original"))
        await uow.commit()

    async with echo_uow() as uow:
        result = await uow.echoes.put(record("a", "second attempt"))

    assert result == Existing(record("a", "original"))


async def test_get_missing_key_returns_none(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        assert await uow.echoes.get("missing") is None


async def test_list_page_is_bounded_and_resumes_from_the_cursor(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        for key in ("c", "a", "e", "b", "d"):
            await uow.echoes.put(record(key))
        await uow.commit()

    async with echo_uow() as uow:
        first = await uow.echoes.list_page(limit=2)
        second = await uow.echoes.list_page(limit=2, after=first.next_cursor)
        last = await uow.echoes.list_page(limit=2, after=second.next_cursor)

    assert [r.key for r in first.items] == ["a", "b"]
    assert [r.key for r in second.items] == ["c", "d"]
    assert [r.key for r in last.items] == ["e"]
    assert last.next_cursor is None


async def test_created_at_round_trips_as_aware_utc(echo_uow: EchoUowFactory) -> None:
    async with echo_uow() as uow:
        await uow.echoes.put(record("a"))
        await uow.commit()

    async with echo_uow() as uow:
        loaded = await uow.echoes.get("a")

    assert loaded is not None
    assert loaded.created_at == AT
    assert loaded.created_at.utcoffset() is not None
