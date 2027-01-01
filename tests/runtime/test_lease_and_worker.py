"""Background lease extension for long nodes, and the worker loop (notify + poll)."""

import asyncio
from datetime import timedelta
from typing import ClassVar
from uuid import UUID

import pytest
from structlog.testing import capture_logs

from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId
from engine.entrypoints.worker import run_worker
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.set import SetSpec
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.results import NodeResult
from engine.persistence.memory.notifier import MemoryWakeupNotifier
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.durable.lease import LeaseKeeper, LeaseLostWhileRunning
from engine.runtime.durable.sweepers import SweepReport
from tests.runtime.harness import harness


class SlowSet:
    """A SET that takes a while (like a slow tool call) while the test watches the lease."""

    spec: ClassVar[type[NodeSpecBase]] = SetSpec
    started = asyncio.Event()
    release = asyncio.Event()

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        SlowSet.started.set()
        await SlowSet.release.wait()
        delegate = core_executor_registry().get(spec)
        assert delegate is not None
        return await delegate.execute(spec, ctx)


async def test_a_long_node_has_its_lease_extended_in_the_background(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    SlowSet.started, SlowSet.release = asyncio.Event(), asyncio.Event()
    executors = core_executor_registry().with_overrides([SlowSet()])
    settings = {"lease_ttl_s": 30.0, "lease_extend_after_s": 0.01}
    async with harness(frozen_clock, seeded_ids, executors=executors, runtime=settings) as h:
        tid = (await h.start()).traversal_id
        await h.runtime.deliver_turn(tid, h.turn("Asha"))
        walk = asyncio.create_task(h.runtime.deliver_turn(tid, h.turn(button="yes")))
        await SlowSet.started.wait()
        before = (await h.traversal(tid)).lease_expires_at
        frozen_clock.advance(timedelta(seconds=20))
        await asyncio.sleep(0.05)
        during = (await h.traversal(tid)).lease_expires_at
        SlowSet.release.set()
        await walk
    assert before is not None
    assert during is not None
    assert during > before


async def test_the_worker_fires_timers_on_its_poll_and_stops_when_asked(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with harness(frozen_clock, seeded_ids) as h:
        tid = (await h.start("toy_survey@1")).traversal_id
        for text in ("Asha", "yes", "4"):
            await h.runtime.deliver_turn(tid, h.turn(text))
        frozen_clock.advance(timedelta(seconds=11))
        stop = asyncio.Event()
        reports: list[SweepReport] = []

        async def on_tick(report: SweepReport) -> None:
            reports.append(report)
            stop.set()

        await run_worker(
            h.bundle.sweepers,
            h.container.notifier,
            poll_interval_s=0.01,
            stop=stop,
            on_tick=on_tick,
        )
        view = await h.runtime.get(tid)
    assert reports[0].timers_fired == 1
    assert view is not None
    assert view.outcome == "DONE"


async def test_the_memory_notifier_delivers_announced_traversals_once() -> None:
    notifier = MemoryWakeupNotifier()
    one = TraversalId(UUID(int=1))
    await notifier.notify(one)
    assert await notifier.wait(timeout_s=0.01) == frozenset({one})
    assert await notifier.wait(timeout_s=0.01) == frozenset()


async def test_a_failed_lease_extension_is_retried_not_raised_into_the_walk(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """Under pool pressure an extension can fail (e.g. a pool timeout); the keeper
    logs it and extends at the next interval instead of failing the node that already ran."""
    async with harness(frozen_clock, seeded_ids) as h:
        tid = (await h.start()).traversal_id
        now = frozen_clock.now()
        async with h.container.uow_factory() as uow:
            assert await uow.traversals.acquire_lease(
                tid, owner="keeper-test", until=now + timedelta(seconds=1), now=now
            )
            await uow.commit()
        failures = [ConnectionError("no connection in time")]

        def flaky() -> UnitOfWork:
            if failures:
                raise failures.pop()
            return h.container.uow_factory()

        keeper = LeaseKeeper(
            uow_factory=flaky,
            clock=frozen_clock,
            ttl=timedelta(seconds=0.03),
            extend_after=timedelta(seconds=0.001),
        )
        with capture_logs() as logs:
            async with keeper.held(tid, "keeper-test"):
                await asyncio.sleep(0.05)
        extended = (await h.traversal(tid)).lease_expires_at
    assert [e["event"] for e in logs].count("lease.extend_failed") == 1
    assert extended is not None
    assert extended == frozen_clock.now() + timedelta(seconds=0.03)


async def _long_visit(
    keeper: LeaseKeeper,
    tid: TraversalId,
    seen: list[str],
    *,
    advance: tuple[FrozenClock, timedelta] | None = None,
) -> None:
    """A node that would run for seconds under the keeper; records how it ended."""
    async with keeper.held(tid, "keeper-test"):
        if advance is not None:
            advance[0].advance(advance[1])
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            seen.append("cancelled")
            raise
        seen.append("finished")


async def test_lost_lease_cancels_the_running_visit(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """Once the lease is another worker's, the visit stops (no further side
    effects) and `held()` raises `LeaseLostWhileRunning`; the visit never checkpoints."""
    async with harness(frozen_clock, seeded_ids) as h:
        tid = (await h.start()).traversal_id
        now = frozen_clock.now()
        async with h.container.uow_factory() as uow:
            held = await uow.traversals.acquire_lease(
                tid, owner="keeper-test", until=now + timedelta(seconds=1), now=now
            )
            assert held is not None
            await uow.traversals.release_lease(
                tid, owner="keeper-test", expected_version=held.version
            )
            taken = await uow.traversals.acquire_lease(
                tid, owner="someone-else", until=now + timedelta(seconds=30), now=now
            )
            await uow.commit()
        assert taken is not None
        keeper = LeaseKeeper(
            uow_factory=h.container.uow_factory,
            clock=frozen_clock,
            ttl=timedelta(seconds=0.03),
            extend_after=timedelta(seconds=0.001),
        )
        seen: list[str] = []
        with pytest.raises(LeaseLostWhileRunning):
            await _long_visit(keeper, tid, seen)
        after = await h.traversal(tid)
    assert seen == ["cancelled"]
    assert after.version == taken.version
    assert after.lease_owner == "someone-else"


async def test_repeated_extension_failures_past_expiry_cancel_the_visit(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """An extension that keeps failing is tolerated until the lease would have expired; past
    that another worker may hold it, so the visit is cancelled."""
    async with harness(frozen_clock, seeded_ids) as h:
        tid = (await h.start()).traversal_id

        def down() -> UnitOfWork:
            raise ConnectionError("database unreachable")

        keeper = LeaseKeeper(
            uow_factory=down,
            clock=frozen_clock,
            ttl=timedelta(seconds=30),
            extend_after=timedelta(seconds=0.001),
        )
        seen: list[str] = []
        with pytest.raises(LeaseLostWhileRunning):
            await _long_visit(keeper, tid, seen, advance=(frozen_clock, timedelta(seconds=31)))
    assert seen == ["cancelled"]


class _FakeSweepers:
    """Stands in for `Sweepers`: `run_once` raises the queued errors, then reports an idle tick."""

    def __init__(self, outcomes: list[Exception | None], *, stop_after: int = 0) -> None:
        self.outcomes = outcomes
        self.calls = 0
        self.stop = asyncio.Event()
        self.stop_after = stop_after

    async def run_once(self, notified: frozenset[TraversalId]) -> SweepReport:
        self.calls += 1
        if self.stop_after and self.calls >= self.stop_after:
            self.stop.set()
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is not None:
            raise outcome
        return SweepReport()


class _IdleNotifier:
    async def notify(self, traversal_id: TraversalId) -> None:
        return None

    async def wait(self, *, timeout_s: float) -> frozenset[TraversalId]:
        await asyncio.sleep(0)
        return frozenset()


class _Sleeps:
    """Records backoff sleeps and returns at once."""

    def __init__(self) -> None:
        self.seconds: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.seconds.append(seconds)
        await asyncio.sleep(0)


async def _run(
    sweepers: _FakeSweepers, sleeps: _Sleeps, *, notifier: object | None = None
) -> list[str]:
    """Run the worker until the fake sweepers' `stop_after`th tick; return the logged events."""
    with capture_logs() as logs:
        await asyncio.wait_for(
            run_worker(
                sweepers,  # type: ignore[arg-type]
                notifier or _IdleNotifier(),  # type: ignore[arg-type]
                poll_interval_s=0.0,
                stop=sweepers.stop,
                sleep=sleeps,
            ),
            timeout=5,
        )
    return [str(entry["event"]) for entry in logs]


async def test_a_failing_tick_is_logged_and_the_worker_keeps_running() -> None:
    sweepers = _FakeSweepers([ConnectionError("db gone")], stop_after=2)
    sleeps = _Sleeps()
    logs = await _run(sweepers, sleeps)
    assert sweepers.calls >= 2
    assert logs.count("worker.tick_failed") == 1
    assert sleeps.seconds == [1.0]


async def test_backoff_grows_and_resets_after_success() -> None:
    errors = [ConnectionError("x")] * 3
    sweepers = _FakeSweepers([*errors, None, ConnectionError("y"), None], stop_after=6)
    sleeps = _Sleeps()
    await _run(sweepers, sleeps)
    assert sleeps.seconds == [1.0, 2.0, 4.0, 1.0]


async def test_backoff_is_capped() -> None:
    sweepers = _FakeSweepers([ConnectionError("x")] * 8, stop_after=9)
    sleeps = _Sleeps()
    await _run(sweepers, sleeps)
    assert max(sleeps.seconds) == 30.0
    assert sleeps.seconds[:6] == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]


async def test_a_failing_notifier_wait_is_logged_and_backed_off() -> None:
    class FlakyNotifier(_IdleNotifier):
        failures = 1

        async def wait(self, *, timeout_s: float) -> frozenset[TraversalId]:
            if self.failures:
                self.failures -= 1
                raise ConnectionError("listener dropped")
            return await super().wait(timeout_s=timeout_s)

    sweepers = _FakeSweepers([], stop_after=3)
    sleeps = _Sleeps()
    logs = await _run(sweepers, sleeps, notifier=FlakyNotifier())
    assert logs.count("worker.tick_failed") == 1
    assert sleeps.seconds == [1.0]


async def test_stop_ends_the_worker_during_backoff() -> None:
    sweepers = _FakeSweepers([ConnectionError("x")] * 5)
    stop = asyncio.Event()
    entered = asyncio.Event()

    async def hanging_sleep(seconds: float) -> None:
        entered.set()
        await asyncio.sleep(3600)

    task = asyncio.create_task(
        run_worker(
            sweepers,  # type: ignore[arg-type]
            _IdleNotifier(),  # type: ignore[arg-type]
            poll_interval_s=0.0,
            stop=stop,
            sleep=hanging_sleep,
        )
    )
    await asyncio.wait_for(entered.wait(), timeout=5)
    stop.set()
    await asyncio.wait_for(task, timeout=5)
    assert sweepers.calls == 1
