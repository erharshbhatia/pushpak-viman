"""Contract suite: `CounterRepository` (both backends): event dedupe, windows, reset, and
concurrent increments (parallel distinct refs all count; a ref counts once)."""

import asyncio
from collections.abc import Callable
from datetime import timedelta

from engine.domain.counter import Counter
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT
from tests.persistence.contracts.conftest import ContractBackend

type Factory = Callable[[], UnitOfWork]
NS = "flow.failures"
SUBJECT = "customer:1"
WINDOW = timedelta(hours=24)


async def increment(factory: Factory, ref: str, *, minutes: int = 0) -> InsertResult[Counter]:
    async with factory() as uow:
        result = await uow.counters.increment(
            TENANT, NS, SUBJECT, event_ref=ref, window=WINDOW, now=AT + timedelta(minutes=minutes)
        )
        await uow.commit()
        return result


async def test_get_is_none_before_anything_is_counted(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        assert await uow.counters.get(TENANT, NS, SUBJECT) is None
        assert await uow.counters.reset(TENANT, NS, SUBJECT, now=AT) is None


async def test_same_event_counts_once(uow_factory: Factory) -> None:
    first = await increment(uow_factory, "evt-1")
    assert isinstance(first, Created)
    assert first.value.count == 1
    second = await increment(uow_factory, "evt-2", minutes=5)
    assert isinstance(second, Created)
    assert second.value.count == 2
    assert second.value.last_event_ref == "evt-2"
    assert second.value.last_event_at == AT + timedelta(minutes=5)
    again = await increment(uow_factory, "evt-1", minutes=6)
    assert again == Existing(second.value)
    async with uow_factory() as uow:
        assert await uow.counters.get(TENANT, NS, SUBJECT) == second.value


async def test_expired_window_restarts_at_one(uow_factory: Factory) -> None:
    await increment(uow_factory, "evt-1")
    await increment(uow_factory, "evt-2", minutes=10)
    late = await increment(uow_factory, "evt-3", minutes=24 * 60 + 1)
    assert isinstance(late, Created)
    assert late.value.count == 1
    assert late.value.window_started_at == AT + timedelta(minutes=24 * 60 + 1)


async def test_reset_keeps_counted_events(uow_factory: Factory) -> None:
    await increment(uow_factory, "evt-1")
    async with uow_factory() as uow:
        reset = await uow.counters.reset(TENANT, NS, SUBJECT, now=AT + timedelta(minutes=1))
        await uow.commit()
    assert reset is not None
    assert reset.count == 0
    assert reset.last_event_ref == "evt-1"
    assert reset.window_started_at == AT + timedelta(minutes=1)
    assert isinstance(await increment(uow_factory, "evt-1", minutes=2), Existing)
    after = await increment(uow_factory, "evt-2", minutes=3)
    assert isinstance(after, Created)
    assert after.value.count == 1


async def test_subjects_and_tenants_are_independent(uow_factory: Factory) -> None:
    await increment(uow_factory, "evt-1")
    async with uow_factory() as uow:
        other = await uow.counters.increment(
            "t2", NS, SUBJECT, event_ref="evt-1", window=WINDOW, now=AT
        )
        elsewhere = await uow.counters.increment(
            TENANT, NS, "customer:2", event_ref="evt-1", window=WINDOW, now=AT
        )
        await uow.commit()
    assert isinstance(other, Created)
    assert other.value.count == 1
    assert isinstance(elsewhere, Created)
    assert elsewhere.value.count == 1


async def test_parallel_increments_with_distinct_refs_all_count(
    backend: ContractBackend, uow_factory: Factory
) -> None:
    refs = [f"evt-{n}" for n in range(8)]
    results = await asyncio.gather(
        *(_increment_retrying(uow_factory, ref) for ref in refs), return_exceptions=False
    )
    assert all(isinstance(result, Created) for result in results)
    assert sorted(result.value.count for result in results) == list(range(1, 9))
    async with uow_factory() as uow:
        stored = await uow.counters.get(TENANT, NS, SUBJECT)
    assert stored is not None
    assert stored.count == len(refs), backend.kind


async def test_parallel_increments_of_one_ref_count_once(uow_factory: Factory) -> None:
    results = await asyncio.gather(*(_increment_retrying(uow_factory, "evt-x") for _ in range(6)))
    assert sum(isinstance(result, Created) for result in results) == 1
    async with uow_factory() as uow:
        stored = await uow.counters.get(TENANT, NS, SUBJECT)
    assert stored is not None
    assert stored.count == 1


async def _increment_retrying(factory: Factory, ref: str) -> InsertResult[Counter]:
    """What a caller does on a conflict: retry in a new unit of work (the memory twin reports
    overlapping writers as conflicts; Postgres serializes them on the row lock)."""
    for _ in range(20):
        try:
            return await increment(factory, ref)
        except ConcurrencyConflict:
            await asyncio.sleep(0)
    raise AssertionError("increment kept conflicting")
