"""Runtime conformance: durable timers across restarts, crash recovery from the last
checkpoint (no completed visit runs twice), leases, and the visit budget."""

import asyncio
from collections import Counter
from datetime import timedelta
from typing import ClassVar

import pytest

from engine.domain.outcome import Completed, NeedInput, Waiting
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.confirm import ConfirmSpec
from engine.graph.spec.nodes.respond import RespondSpec
from engine.graph.spec.nodes.set import SetSpec
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.results import NodeResult
from engine.runtime.port import TraversalBusy
from tests.runtime.conftest import HarnessFactory
from tests.runtime.crash import SimulatedCrash, crashing_registry
from tests.runtime.harness import BEHAVIOURS, Harness


async def _to_timer(h: Harness) -> TraversalId:
    tid = (await h.start()).traversal_id
    await h.runtime.deliver_turn(tid, h.turn("Asha"))
    await h.runtime.deliver_turn(tid, h.turn(button="yes"))
    waiting = await h.runtime.deliver_turn(tid, h.turn("5"))
    assert isinstance(waiting, Waiting)
    return tid


async def test_a_timer_fires_after_a_restart(make_harness: HarnessFactory) -> None:
    async with make_harness(owner="worker-a") as first:
        tid = await _to_timer(first)
    async with make_harness(owner="worker-b") as second:
        report = await second.advance(timedelta(seconds=11))
        assert report.timers_fired == 1
        view = await second.runtime.get(tid)
        assert view is not None
        assert view.outcome == "DONE"


async def test_two_workers_claim_a_due_timer_once(make_harness: HarnessFactory) -> None:
    async with make_harness(owner="worker-a") as a, make_harness(owner="worker-b") as b:
        tid = await _to_timer(a)
        a.clock.advance(timedelta(seconds=11))
        reports = await asyncio.gather(a.tick(), b.tick())
        assert sum(r.timers_fired for r in reports) == 1
        visits = await a.visits(tid)
    counts = Counter((v.node_id, v.status) for v in visits)
    assert all(n == 1 for key, n in counts.items() if key[0] in ("thanks", "done"))


async def test_a_crashed_walk_resumes_from_its_last_checkpoint(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(owner="worker-a", executors=crashing_registry(SetSpec)) as a:
        tid = (await a.start()).traversal_id
        await a.runtime.deliver_turn(tid, a.turn("Asha"))
        yes = a.turn(button="yes")
        with pytest.raises(SimulatedCrash):
            await a.runtime.deliver_turn(tid, yes)
        crashed = await a.traversal(tid)
        assert crashed.status is TraversalStatus.RUNNING
        assert crashed.lease_owner is not None
        assert crashed.lease_owner.startswith("worker-a:")  # a token per wake
    async with make_harness(owner="worker-b") as b:
        assert (await b.tick()).recovered == 0
        report = await b.advance(timedelta(seconds=31))
        assert report.recovered == 1
        retried = await b.runtime.deliver_turn(tid, yes)
        assert isinstance(retried, NeedInput)
        assert retried.node_id == "ask_rating"
        visits = await b.visits(tid)
    assert [v.visit_seq for v in visits] == list(range(1, len(visits) + 1))
    answered = [v for v in visits if v.node_id == "ask_likes" and v.edge_label == "yes"]
    assert len(answered) == 1


async def test_a_turn_for_a_traversal_leased_elsewhere_is_refused_as_busy(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(owner="worker-a", executors=crashing_registry(SetSpec)) as a:
        tid = (await a.start()).traversal_id
        await a.runtime.deliver_turn(tid, a.turn("Asha"))
        with pytest.raises(SimulatedCrash):
            await a.runtime.deliver_turn(tid, a.turn(button="yes"))
    async with make_harness(owner="worker-b") as b:
        with pytest.raises(TraversalBusy):
            await b.runtime.deliver_turn(tid, b.turn("hello"))


async def test_two_workers_racing_on_one_traversal_advance_it_once(
    make_harness: HarnessFactory,
) -> None:
    entered = asyncio.Event()
    resume = asyncio.Event()
    core = core_executor_registry()

    class PausedConfirm:
        spec: ClassVar[type[NodeSpecBase]] = ConfirmSpec

        async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
            entered.set()
            await resume.wait()
            delegate = core.get(spec)
            assert delegate is not None
            return await delegate.execute(spec, ctx)

    executors = core.with_overrides([PausedConfirm()])
    async with (
        make_harness(owner="worker-a", executors=executors) as a,
        make_harness(owner="worker-b") as b,
    ):
        tid = (await a.start()).traversal_id
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            first = tasks.create_task(a.runtime.deliver_turn(tid, a.turn("Asha")))
            try:
                await entered.wait()
                with pytest.raises(TraversalBusy):
                    await b.runtime.deliver_turn(tid, b.turn("Ravi"))
            finally:
                resume.set()
        visits = await a.visits(tid)
    assert isinstance(first.result(), NeedInput)
    assert [v.node_id for v in visits].count("ask_likes") == 1


async def test_the_visit_budget_stops_a_runaway_wake(make_harness: HarnessFactory) -> None:
    async with make_harness(runtime={"visit_budget": 1}) as h:
        started = await h.start()
        assert isinstance(started.outcome, Completed)
        assert (started.outcome.status, started.outcome.reason) == (
            "FAILED",
            "VISIT_BUDGET_EXCEEDED",
        )


async def test_a_crash_during_a_turn_detour_never_replays_the_turn(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(
        graphs_dir=BEHAVIOURS, owner="worker-a", executors=crashing_registry(RespondSpec)
    ) as a:
        tid = (await a.start("waits@1")).traversal_id
        await a.runtime.deliver_turn(tid, a.turn(button="yes"))
        news = a.turn("any news?")
        with pytest.raises(SimulatedCrash):
            await a.runtime.deliver_turn(tid, news)
        assert (await a.traversal(tid)).active_turn == news
    async with make_harness(graphs_dir=BEHAVIOURS, owner="worker-b") as b:
        b.clock.advance(timedelta(seconds=31))
        retried = await b.runtime.deliver_turn(tid, news)
        visits = await b.visits(tid)
        wait = await b.open_wait(tid)
    assert isinstance(retried, Waiting)
    assert [v.edge_label for v in visits].count("turn") == 1
    assert [v.node_id for v in visits].count("tell_status") == 1
    assert wait is not None
