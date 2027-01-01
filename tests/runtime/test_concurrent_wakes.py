"""Bounded concurrent wakes in one worker tick, driven through `Sweepers` with a
fake waker on memory repositories: the real timer, signal and recovery listings pick the
work; the fake records, blocks, fails, or crashes wakes."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta

import pytest

from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.outcome import TraversalOutcome
from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.runtime.durable.sweepers import Sweepers
from engine.runtime.durable.wake_pool import WakePool
from engine.runtime.port import WakeTrigger
from tests.runtime.crash import SimulatedCrash
from tests.runtime.harness import BEHAVIOURS, Harness, harness

NAP = timedelta(minutes=5)


@dataclass
class FakeWaker:
    """Records wakes; `blocked` wakes wait for `release`, `failing` ones raise, `crashing`
    ones die like a killed process; `hold_s` makes every wake take a while."""

    blocked: set[TraversalId] = field(default_factory=set)
    failing: set[TraversalId] = field(default_factory=set)
    crashing: set[TraversalId] = field(default_factory=set)
    hold_s: float = 0.0
    release: asyncio.Event = field(default_factory=asyncio.Event)
    started: list[tuple[TraversalId, WakeTrigger]] = field(default_factory=list)
    finished: list[TraversalId] = field(default_factory=list)
    cancelled: list[TraversalId] = field(default_factory=list)
    in_flight: int = 0
    max_in_flight: int = 0
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    async def wake(
        self, traversal_id: TraversalId, trigger: WakeTrigger
    ) -> TraversalOutcome | None:
        self.started.append((traversal_id, trigger))
        self.changed.set()
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.hold_s)
            if traversal_id in self.crashing:
                raise SimulatedCrash(f"crash waking {traversal_id}")
            if traversal_id in self.failing:
                raise RuntimeError(f"bug waking {traversal_id}")
            if traversal_id in self.blocked:
                await self.release.wait()
            self.finished.append(traversal_id)
            self.changed.set()
            return None
        except asyncio.CancelledError:
            self.cancelled.append(traversal_id)
            raise
        finally:
            self.in_flight -= 1

    def triggers(self) -> list[WakeTrigger]:
        return [trigger for _, trigger in self.started]

    def woken(self, trigger: WakeTrigger) -> list[TraversalId]:
        return [tid for tid, t in self.started if t is trigger]


@dataclass
class World:
    h: Harness
    napping: list[TraversalId]
    """Each waits on a 5 min timer that is due now (timer phase; also deliverable)."""
    asked: list[TraversalId]
    """Each waits for an answer and has a pending signal (signal phase only)."""
    crashed: list[TraversalId]
    """Each crashed mid-walk and its lease expired (recovery phase only)."""

    def sweepers(
        self, waker: FakeWaker, *, limit: int, kind: type[Sweepers] = Sweepers
    ) -> Sweepers:
        container = self.h.container
        return kind(
            runtime=waker,
            uow_factory=container.uow_factory,
            notifier=container.notifier,
            clock=self.h.clock,
            ids=container.ids,
            tenant_id=container.settings.runtime.tenant_id,
            batch_size=50,
            wake_concurrency=limit,
        )


@asynccontextmanager
async def world(
    clock: FrozenClock, ids: IdGenerator, *, naps: int, asks: int = 0, crashes: int = 0
) -> AsyncIterator[World]:
    async with harness(clock, ids, graphs_dir=BEHAVIOURS) as h:
        crashed = [(await h.start("naps@1")).traversal_id for _ in range(crashes)]
        for tid in crashed:
            await _leave_running_under_a_dead_lease(h, tid)
        napping = [(await h.start("naps@1")).traversal_id for _ in range(naps)]
        asked = [(await h.start("asks@1")).traversal_id for _ in range(asks)]
        for tid in asked:
            await _store_pending_signal(h, tid)
        clock.advance(NAP)
        yield World(h=h, napping=napping, asked=asked, crashed=crashed)


async def _leave_running_under_a_dead_lease(h: Harness, tid: TraversalId) -> None:
    """What a worker that died mid-walk leaves: `RUNNING`, leased, no live timer."""
    now = h.clock.now()
    async with h.container.uow_factory() as uow:
        leased = await uow.traversals.acquire_lease(
            tid, owner="dead-worker", until=now + timedelta(seconds=30), now=now
        )
        assert leased is not None
        await uow.traversals.save_checkpoint(
            replace(leased, status=TraversalStatus.RUNNING),
            expected_version=leased.version,
            owner="dead-worker",
            lease_until=now + timedelta(seconds=30),
        )
        await uow.timers.cancel_all(tid, now=now)
        await uow.commit()


class RecoveryListingFails(Sweepers):
    async def _recover_expired(self, pool: WakePool) -> int:
        raise ConnectionError("database went away")


async def _store_pending_signal(h: Harness, tid: TraversalId) -> None:
    stored = StoredSignal(
        signal_id=h.ids.new(),
        tenant_id=h.container.settings.runtime.tenant_id,
        traversal_id=tid,
        # A timer signal is what the poll always delivers (a question that is pending takes no
        # event); the wake retires it if its timer is no longer current.
        signal=Signal(
            kind=SignalKind.TIMER_FIRED,
            dedupe_key=f"timer:{tid}",
            payload={"timer_id": str(h.ids.new())},
        ),
        received_at=h.clock.now(),
    )
    async with h.container.uow_factory() as uow:
        await uow.signals.store(stored)
        await uow.commit()


async def _until(
    waker: FakeWaker, condition: Callable[[], bool], *, timeout_s: float = 2.0
) -> None:
    async with asyncio.timeout(timeout_s):
        while not condition():
            await waker.changed.wait()
            waker.changed.clear()


async def test_a_blocked_wake_does_not_hold_up_the_other_wakes_of_its_tick(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with world(frozen_clock, seeded_ids, naps=5, asks=2) as w:
        slow = w.napping[0]
        waker = FakeWaker(blocked={slow})
        tick = asyncio.create_task(w.sweepers(waker, limit=4).run_once())
        others = {*w.napping[1:], *w.asked}
        await _until(waker, lambda: others <= set(waker.finished))
        assert not tick.done(), "the tick ends only when its last wake has"
        assert slow not in waker.finished
        waker.release.set()
        report = await tick
    assert (report.timers_fired, report.signal_wakes) == (5, 2)
    assert set(waker.finished) == {*w.napping, *w.asked}


async def test_no_more_wakes_run_at_once_than_the_limit(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with world(frozen_clock, seeded_ids, naps=10, asks=3) as w:
        waker = FakeWaker(hold_s=0.01)
        await w.sweepers(waker, limit=3).run_once()
    assert waker.max_in_flight == 3
    assert len(waker.finished) == 13


async def test_a_failing_wake_does_not_stop_the_others(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with world(frozen_clock, seeded_ids, naps=4, asks=2) as w:
        waker = FakeWaker(failing={w.napping[1], w.asked[0]}, hold_s=0.005)
        report = await w.sweepers(waker, limit=4).run_once()
    assert (report.timers_fired, report.signal_wakes) == (4, 2)
    assert set(waker.finished) == {*w.napping, *w.asked} - {w.napping[1], w.asked[0]}
    assert waker.cancelled == []


async def test_a_traversal_found_by_several_phases_is_woken_once(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """A fired timer's traversal is also deliverable (its TIMER_FIRED signal is pending), and
    a notified one may be anything: each is woken once, by the first phase that finds it."""
    async with world(frozen_clock, seeded_ids, naps=3, asks=2) as w:
        waker = FakeWaker(hold_s=0.005)
        notified = [w.napping[0], w.asked[1], w.asked[1]]
        report = await w.sweepers(waker, limit=8).run_once(notified)
    woken = [tid for tid, _ in waker.started]
    assert sorted(woken) == sorted({*w.napping, *w.asked})
    assert set(waker.woken(WakeTrigger.TIMER)) == set(w.napping)
    assert set(waker.woken(WakeTrigger.SIGNAL)) == set(w.asked)
    assert (report.timers_fired, report.signal_wakes, report.recovered) == (3, 2, 0)


async def test_one_wake_at_a_time_runs_timers_then_signals_then_recovery_in_order(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with world(frozen_clock, seeded_ids, naps=3, asks=2, crashes=2) as w:
        waker = FakeWaker(hold_s=0.002)
        report = await w.sweepers(waker, limit=1).run_once()
    assert waker.max_in_flight == 1
    assert (
        waker.triggers()
        == [WakeTrigger.TIMER] * 3 + [WakeTrigger.SIGNAL] * 2 + [WakeTrigger.RECOVERY] * 2
    )
    assert set(waker.woken(WakeTrigger.TIMER)) == set(w.napping)
    assert set(waker.woken(WakeTrigger.SIGNAL)) == set(w.asked)
    assert set(waker.woken(WakeTrigger.RECOVERY)) == set(w.crashed)
    assert waker.finished == [tid for tid, _ in waker.started]
    assert (report.timers_fired, report.signal_wakes, report.recovered) == (3, 2, 2)


async def test_cancelling_a_tick_cancels_its_running_wakes_and_leaks_no_task(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with world(frozen_clock, seeded_ids, naps=4) as w:
        waker = FakeWaker(blocked=set(w.napping))
        tick = asyncio.create_task(w.sweepers(waker, limit=2).run_once())
        await _until(waker, lambda: len(waker.started) == 2)
        tick.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tick
    assert sorted(waker.cancelled) == sorted(tid for tid, _ in waker.started)
    assert waker.in_flight == 0
    assert [t for t in asyncio.all_tasks() if t.get_name().startswith("wake:")] == []


async def test_a_process_death_in_one_wake_cancels_the_others_and_surfaces_unwrapped(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with world(frozen_clock, seeded_ids, naps=3) as w:
        dying, *rest = w.napping
        waker = FakeWaker(blocked=set(rest), crashing={dying}, hold_s=0.01)
        with pytest.raises(SimulatedCrash):
            await w.sweepers(waker, limit=3).run_once()
    assert sorted(waker.cancelled) == sorted(rest)
    assert waker.in_flight == 0


async def test_a_failed_listing_lets_the_running_wakes_finish_before_it_propagates(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with world(frozen_clock, seeded_ids, naps=3) as w:
        waker = FakeWaker(hold_s=0.01)
        sweepers = w.sweepers(waker, limit=3, kind=RecoveryListingFails)
        with pytest.raises(ConnectionError):
            await sweepers.run_once()
    assert sorted(waker.finished) == sorted(w.napping)
    assert waker.cancelled == []
