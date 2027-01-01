"""Contract suite: `TimerRepository` (both backends): one live timer per node and purpose,
`claim_due` exclusivity across concurrent units of work (SKIP LOCKED)."""

from collections.abc import Callable
from datetime import timedelta

import pytest

from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import TraversalId
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]


def timer(
    traversal_id: TraversalId,
    *,
    node_id: str = "wait",
    purpose: TimerPurpose = TimerPurpose.WAIT,
    due_in: int = 60,
) -> Timer:
    return Timer(
        timer_id=new_id(),
        tenant_id=TENANT,
        traversal_id=traversal_id,
        node_id=node_id,
        purpose=purpose,
        due_at=AT + timedelta(seconds=due_in),
    )


async def test_schedule_get_and_one_live_timer_per_node_and_purpose(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        first = timer(seeded.id)
        await uow.timers.schedule(first)
        await uow.timers.schedule(timer(seeded.id, purpose=TimerPurpose.PROMPT_EXPIRY))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.timers.get(first.timer_id) == first
        with pytest.raises(AlreadyExists):
            await uow.timers.schedule(timer(seeded.id))
    async with uow_factory() as uow:
        assert (
            await uow.timers.cancel_for(
                seeded.id, node_id="wait", purpose=TimerPurpose.WAIT, now=AT
            )
            == 1
        )
        await uow.timers.schedule(timer(seeded.id))
        await uow.commit()


async def test_cancel_for_all_and_list_live(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        a, b = timer(seeded.id, node_id="a", due_in=5), timer(seeded.id, node_id="b", due_in=9)
        await uow.timers.schedule(b)
        await uow.timers.schedule(a)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.timers.list_live(seeded.id, limit=10) == [a, b]
        assert (
            await uow.timers.cancel_for(
                seeded.id, node_id="a", purpose=TimerPurpose.TIMEOUT, now=AT
            )
            == 0
        )
        assert await uow.timers.cancel_all(seeded.id, now=AT) == 2
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.timers.list_live(seeded.id, limit=10) == []
        cancelled = await uow.timers.get(a.timer_id)
    assert cancelled is not None
    assert cancelled.cancelled_at == AT


async def test_claim_due_returns_due_live_timers_earliest_first(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        soon, later, future = (
            timer(seeded.id, node_id="soon", due_in=1),
            timer(seeded.id, node_id="later", due_in=2),
            timer(seeded.id, node_id="future", due_in=999),
        )
        for item in (future, later, soon):
            await uow.timers.schedule(item)
        await uow.commit()
    now = AT + timedelta(seconds=10)
    async with uow_factory() as uow:
        assert await uow.timers.claim_due(now=now, limit=10) == [soon, later]
        assert await uow.timers.claim_due(now=now, limit=1) == [soon]
        fired = await uow.timers.mark_fired(soon.timer_id, now=now)
        assert fired.fired_at == now
        with pytest.raises(ConcurrencyConflict):
            await uow.timers.mark_fired(soon.timer_id, now=now)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.timers.claim_due(now=now, limit=10) == [later]


async def test_concurrent_claimers_never_claim_the_same_timer(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        due = [timer(seeded.id, node_id=f"n{i}", due_in=i) for i in range(1, 4)]
        for item in due:
            await uow.timers.schedule(item)
        await uow.commit()
    now = AT + timedelta(seconds=10)
    async with uow_factory() as first, uow_factory() as second:
        claimed_first = await first.timers.claim_due(now=now, limit=2)
        claimed_second = await second.timers.claim_due(now=now, limit=10)
        for claimed, uow in ((claimed_first, first), (claimed_second, second)):
            for item in claimed:
                await uow.timers.mark_fired(item.timer_id, now=now)
        await first.commit()
        await second.commit()
    assert [t.node_id for t in claimed_first] == ["n1", "n2"]
    assert [t.node_id for t in claimed_second] == ["n3"]
    async with uow_factory() as uow:
        assert await uow.timers.list_live(seeded.id, limit=10) == []


async def test_a_released_claim_can_be_claimed_again(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        due = timer(seeded.id, due_in=1)
        await uow.timers.schedule(due)
        await uow.commit()
    now = AT + timedelta(seconds=10)
    async with uow_factory() as first:
        assert await first.timers.claim_due(now=now, limit=10) == [due]
        await first.rollback()
    async with uow_factory() as second:
        assert await second.timers.claim_due(now=now, limit=10) == [due]
