"""Contract suite: `SignalRepository` (both backends): dedupe, early buffering, consume once."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.wait import TraversalWait, WaitKind
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import (
    AT,
    DECIMAL,
    LEASE,
    OWNER,
    TENANT,
    new_id,
    seed_traversal,
)

type Factory = Callable[[], UnitOfWork]


def stored(
    traversal_id: TraversalId,
    key: str,
    *,
    seconds: int = 0,
    kind: SignalKind = SignalKind.EVENT,
    source: str = "source_a",
    correlation_key: str | None = None,
) -> StoredSignal:
    return StoredSignal(
        signal_id=new_id(),
        tenant_id=TENANT,
        traversal_id=traversal_id,
        signal=Signal(
            kind=kind,
            dedupe_key=key,
            source=source,
            payload={"status": "DONE", "amount": DECIMAL, "at": AT},
            correlation_key=correlation_key,
        ),
        received_at=AT + timedelta(seconds=seconds),
    )


async def wait_for_event(
    uow: UnitOfWork,
    traversal: Traversal,
    *,
    event_key: str | None = None,
    status: TraversalStatus = TraversalStatus.WAITING_EVENT,
) -> None:
    """Pause the traversal at an `EVENT` wait on `source_a` (hint `hint_a`)."""
    await uow.waits.open(
        TraversalWait(
            traversal_id=traversal.id,
            tenant_id=TENANT,
            node_id="await",
            kind=WaitKind.EVENT,
            opened_at=AT,
            event_source="source_a",
            event_key=event_key,
            hint_sources=("hint_a",),
        )
    )
    await uow.traversals.save_checkpoint(
        replace(traversal, status=status), expected_version=1, owner=OWNER, lease_until=AT + LEASE
    )


async def test_store_dedupes_on_key(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        first = stored(seeded.id, "evt-1")
        assert await uow.signals.store(first) == Created(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.signals.store(stored(seeded.id, "evt-1")) == Existing(first)


async def test_list_pending_oldest_first_and_consume_once(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        late, early = stored(seeded.id, "b", seconds=5), stored(seeded.id, "a", seconds=1)
        await uow.signals.store(late)
        await uow.signals.store(early)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.signals.list_pending(seeded.id, limit=10) == [early, late]
        assert await uow.signals.list_pending(seeded.id, limit=1) == [early]
        consumed = await uow.signals.mark_consumed(early.signal_id, visit_seq=3, now=AT)
        await uow.commit()
    assert consumed == replace(early, consumed_at=AT, consumed_visit_seq=3)
    async with uow_factory() as uow:
        assert await uow.signals.list_pending(seeded.id, limit=10) == [late]
        with pytest.raises(ConcurrencyConflict):
            await uow.signals.mark_consumed(early.signal_id, visit_seq=4, now=AT)
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.signals.mark_consumed(new_id(), visit_seq=4, now=AT)


async def test_list_deliverable_only_lists_paused_traversals(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        running = await seed_traversal(uow)
        waiting = await seed_traversal(uow)
        await uow.signals.store(stored(running.id, "r", seconds=1))
        await uow.signals.store(stored(waiting.id, "w1", seconds=3))
        await uow.signals.store(stored(waiting.id, "w2", seconds=2))
        await wait_for_event(uow, waiting)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.signals.list_deliverable(limit=10) == [waiting.id]
        assert await uow.signals.list_deliverable(limit=0) == []


async def test_list_deliverable_puts_the_most_recent_signal_first(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        old, fresh = await seed_traversal(uow), await seed_traversal(uow)
        await uow.signals.store(stored(old.id, "o", seconds=1))
        await uow.signals.store(stored(fresh.id, "f", seconds=9))
        for traversal in (old, fresh):
            await wait_for_event(uow, traversal)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.signals.list_deliverable(limit=10) == [fresh.id, old.id]
        assert await uow.signals.list_deliverable(limit=1) == [fresh.id]


async def test_list_deliverable_skips_signals_the_open_wait_cannot_take(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        other_source, takes = await seed_traversal(uow), await seed_traversal(uow)
        other_key, hinted = await seed_traversal(uow), await seed_traversal(uow)
        await uow.signals.store(stored(other_source.id, "x", source="source_b"))
        await uow.signals.store(stored(takes.id, "y"))
        await uow.signals.store(stored(other_key.id, "z", correlation_key="ref-1"))
        await uow.signals.store(
            stored(hinted.id, "h", kind=SignalKind.HINT, source="hint_a", correlation_key="ref-2")
        )
        await wait_for_event(uow, other_source)
        await wait_for_event(uow, takes)
        await wait_for_event(uow, other_key, event_key="ref-2")
        await wait_for_event(uow, hinted, event_key="ref-2")
        await uow.commit()
    async with uow_factory() as uow:
        assert set(await uow.signals.list_deliverable(limit=10)) == {takes.id, hinted.id}


async def test_list_deliverable_skips_event_signals_while_a_question_is_pending(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        asking, timed = await seed_traversal(uow), await seed_traversal(uow)
        await uow.signals.store(stored(asking.id, "e"))
        await uow.signals.store(stored(timed.id, "t", kind=SignalKind.TIMER_FIRED))
        await wait_for_event(uow, asking, status=TraversalStatus.AWAITING_INPUT)
        await wait_for_event(uow, timed, status=TraversalStatus.AWAITING_INPUT)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.signals.list_deliverable(limit=10) == [timed.id]


async def test_list_deliverable_skips_an_early_signal_until_its_wait_opens(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.signals.store(stored(seeded.id, "early"))
        await uow.traversals.save_checkpoint(
            replace(seeded, status=TraversalStatus.WAITING_TIMER),
            expected_version=1,
            owner=OWNER,
            lease_until=AT + LEASE,
        )
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.signals.list_deliverable(limit=10) == []
        assert [
            s.signal.dedupe_key for s in await uow.signals.list_pending(seeded.id, limit=9)
        ] == ["early"]


async def test_the_correlation_key_round_trips(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        keyed = stored(seeded.id, "k", correlation_key="ref-1")
        await uow.signals.store(keyed)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.signals.list_pending(seeded.id, limit=10) == [keyed]
