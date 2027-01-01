"""Runtime conformance under concurrent wakes, on memory and Postgres: many timers
firing in one tick advance every traversal exactly once, also with two workers racing, and
one process never walks one traversal twice at once (a lease token per wake)."""

import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import ClassVar

from structlog.testing import capture_logs

from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.traversal import TraversalId
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.respond import RespondSpec
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.registry import ExecutorRegistry
from engine.nodes.results import NodeResult
from engine.runtime.port import WakeTrigger
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS, Harness

NAP = timedelta(minutes=5)
TRAVERSALS = 24


class SlowRespond:
    """The core RESPOND after a short pause, like a node doing I/O; counts its runs."""

    spec: ClassVar[type[NodeSpecBase]] = RespondSpec
    runs: ClassVar[Counter[TraversalId]] = Counter()
    pause_s: ClassVar[float] = 0.02

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        SlowRespond.runs[TraversalId(ctx.traversal_id)] += 1
        await asyncio.sleep(SlowRespond.pause_s)
        delegate = core_executor_registry().get(spec)
        assert delegate is not None
        return await delegate.execute(spec, ctx)


def slow_registry() -> ExecutorRegistry:
    SlowRespond.runs = Counter()
    return core_executor_registry().with_overrides([SlowRespond()])


async def _napping(h: Harness, count: int) -> list[TraversalId]:
    return [(await h.start("naps@1")).traversal_id for _ in range(count)]


async def _assert_each_advanced_once(h: Harness, tids: list[TraversalId]) -> None:
    for tid in tids:
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.outcome == "RESTED"
        visits = await h.visits(tid)
        assert [v.visit_seq for v in visits] == list(range(1, len(visits) + 1))
        counts = Counter(v.node_id for v in visits if v.node_id != "nap")
        assert counts == Counter({"woke": 1, "done": 1}), (tid, counts)
        assert (await h.traversal(tid)).lease_owner is None
        assert await h.pending_signals(tid) == []
    assert all(SlowRespond.runs[tid] == 1 for tid in tids), SlowRespond.runs


def _lease_trouble(logs: Sequence[Mapping[str, object]]) -> list[Mapping[str, object]]:
    return [
        e
        for e in logs
        if e["event"] in ("wake.failed", "lease.lost_while_running", "wake.unknown_traversal")
    ]


async def test_many_timers_due_in_one_tick_advance_every_traversal_once(
    make_harness: HarnessFactory,
) -> None:
    runtime = {"wake_concurrency": 8}
    async with make_harness(graphs_dir=BEHAVIOURS, executors=slow_registry(), runtime=runtime) as h:
        tids = await _napping(h, TRAVERSALS)
        h.clock.advance(NAP)
        with capture_logs() as logs:
            report = await h.tick()
            again = await h.tick()
        assert report.timers_fired == TRAVERSALS
        assert (again.timers_fired, again.signal_wakes, again.recovered) == (0, 0, 0)
        await _assert_each_advanced_once(h, tids)
    assert _lease_trouble(logs) == []


async def test_two_concurrent_workers_advance_each_traversal_once(
    make_harness: HarnessFactory,
) -> None:
    runtime = {"wake_concurrency": 8}
    executors = slow_registry()
    async with (
        make_harness(graphs_dir=BEHAVIOURS, executors=executors, owner="a", runtime=runtime) as a,
        make_harness(graphs_dir=BEHAVIOURS, executors=executors, owner="b", runtime=runtime) as b,
    ):
        tids = await _napping(a, TRAVERSALS)
        a.clock.advance(NAP)
        with capture_logs() as logs:
            reports = await asyncio.gather(a.tick(), b.tick())
            await a.tick()
        assert sum(r.timers_fired for r in reports) == TRAVERSALS
        await _assert_each_advanced_once(a, tids)
    assert _lease_trouble(logs) == []


async def test_one_process_never_walks_one_traversal_twice_at_once(
    make_harness: HarnessFactory,
) -> None:
    """Two wakes of one traversal in one process (e.g. a webhook's signal and the worker):
    each takes the lease under its own token, so the second finds it held and backs off."""
    async with make_harness(graphs_dir=BEHAVIOURS, executors=slow_registry()) as h:
        (tid,) = await _napping(h, 1)
        h.clock.advance(NAP)
        await _fire_timers_without_waking(h)
        outcomes = await asyncio.gather(
            h.runtime.wake(tid, WakeTrigger.TIMER), h.runtime.wake(tid, WakeTrigger.SIGNAL)
        )
        assert sorted(o is None for o in outcomes) == [False, True]
        assert SlowRespond.runs[tid] == 1
        visits = await h.visits(tid)
        assert [v.visit_seq for v in visits] == list(range(1, len(visits) + 1))
        assert [v.node_id for v in visits].count("woke") == 1


async def _fire_timers_without_waking(h: Harness) -> None:
    """The first half of the timer sweep (claim, mark fired, store `TIMER_FIRED`)."""
    now = h.clock.now()
    async with h.container.uow_factory() as uow:
        for timer in await uow.timers.claim_due(now=now, limit=10):
            await uow.timers.mark_fired(timer.timer_id, now=now)
            signal = Signal(
                kind=SignalKind.TIMER_FIRED,
                dedupe_key=f"timer:{timer.timer_id}",
                payload={
                    "timer_id": str(timer.timer_id),
                    "node_id": timer.node_id,
                    "purpose": timer.purpose.value,
                },
            )
            await uow.signals.store(
                StoredSignal(
                    signal_id=h.ids.new(),
                    tenant_id=timer.tenant_id,
                    traversal_id=timer.traversal_id,
                    signal=signal,
                    received_at=now,
                )
            )
        await uow.commit()
