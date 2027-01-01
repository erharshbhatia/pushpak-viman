"""Runtime conformance for edge cases found in review: one writer inside one process,
expired questions never take answers, stale and unmatched signals never hide a matching one,
a failing traversal never stops the worker, turns reaching a crashed traversal, subgraph
timeouts, and subgraphs started directly."""

import asyncio
from datetime import timedelta
from typing import ClassVar

import pytest

from engine.domain.outcome import Completed, NeedInput, Waiting
from engine.domain.signal import SignalKind
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.confirm import ConfirmSpec
from engine.graph.spec.nodes.inform import InformSpec
from engine.graph.spec.nodes.respond import RespondSpec
from engine.nodes.context import NodeContext
from engine.nodes.core import core_executor_registry
from engine.nodes.results import NodeResult
from engine.runtime.port import Started, StartRequest, TraversalBusy
from tests.nodes.support import fact
from tests.runtime.conftest import HarnessFactory
from tests.runtime.crash import SimulatedCrash, crashing_registry, failing_registry
from tests.runtime.harness import BEHAVIOURS


async def test_two_concurrent_turns_in_one_process_advance_the_traversal_once(
    make_harness: HarnessFactory,
) -> None:
    """Leases are per wake, not per process."""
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

    async with make_harness(executors=core.with_overrides([PausedConfirm()])) as h:
        tid = (await h.start()).traversal_id
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            first = tasks.create_task(h.runtime.deliver_turn(tid, h.turn("Asha")))
            try:
                # Entering the confirmation node means the first wake holds the lease.
                await entered.wait()
                with pytest.raises(TraversalBusy):
                    await h.runtime.deliver_turn(tid, h.turn("Ravi"))
            finally:
                resume.set()
        visits = await h.visits(tid)
    assert isinstance(first.result(), NeedInput)
    assert [v.node_id for v in visits].count("ask_likes") == 1


async def test_an_answer_after_the_deadline_gets_the_expiry_path_not_the_question(
    make_harness: HarnessFactory,
) -> None:
    """A question past its prompt_ttl never captures a later reply, even before
    the worker delivered its expiry timer."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("nested@1")).traversal_id
        h.clock.advance(timedelta(hours=3))
        late = await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        assert isinstance(late, Completed)
        assert late.outcome == "EXPIRED"
        assert [m.text for m in late.messages] == ["Expired."]
        assert await h.live_timers(tid) == []


async def test_stale_timer_signals_are_retired(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("nested@1")).traversal_id
        await h.signal(
            tid, SignalKind.TIMER_FIRED, key="timer:old", payload={"timer_id": str(h.ids.new())}
        )
        assert await h.pending_signals(tid) == []
        assert (await h.runtime.get(tid)).pending_question is not None  # type: ignore[union-attr]


async def test_many_unmatched_signals_do_not_hide_the_matching_one(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("waits@1")).traversal_id
        for n in range(60):
            await h.signal(tid, SignalKind.EVENT, key=f"other:{n}", source="elsewhere")
        await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        await h.signal(
            tid, SignalKind.EVENT, key="cb:1", source="callback", payload={"status": "ok"}
        )
        view = await h.runtime.get(tid)
    assert view is not None
    assert view.outcome == "RECEIVED"


async def test_a_failing_traversal_does_not_stop_the_worker(make_harness: HarnessFactory) -> None:
    async with make_harness(executors=failing_registry(RespondSpec)) as h:
        tid = (await h.start()).traversal_id
        for text in ("Asha", "yes", "4"):
            await h.runtime.deliver_turn(tid, h.turn(text))
        report = await h.advance(timedelta(seconds=11))
        assert report.timers_fired == 1
        report = await h.advance(timedelta(seconds=31))
        assert report.recovered == 1


async def test_a_turn_reaching_a_crashed_traversal_meets_it_at_its_pause(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(owner="worker-a", executors=crashing_registry(InformSpec)) as a:
        case = await a.open_case()
        with pytest.raises(SimulatedCrash):
            await a.runtime.start_traversal(StartRequest(graph="toy_survey@1", case_id=case))
        async with a.container.uow_factory() as uow:
            found = await uow.traversals.find_open(case, "toy_survey")
        assert found is not None
        tid = found.id
    async with make_harness(owner="worker-b") as b:
        b.clock.advance(timedelta(seconds=31))
        outcome = await b.runtime.deliver_turn(tid, b.turn("Asha"))
    assert isinstance(outcome, NeedInput)
    assert outcome.node_id == "ask_likes"


async def test_a_subgraph_questions_own_timeout_edge_wins_over_root_expiry(
    make_harness: HarnessFactory,
) -> None:
    """A review fix, kept as a regression test."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("nested_timeout@1")).traversal_id
        await h.advance(timedelta(minutes=11))
        view = await h.runtime.get(tid)
    assert view is not None
    assert view.outcome == "SUBGRAPH_TIMED_OUT"


async def test_a_subgraph_can_be_started_directly(make_harness: HarnessFactory) -> None:
    """E.g. a handoff subgraph the conversation manager starts on a human request."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        case = await h.open_case()
        request = StartRequest(graph="inner@1", case_id=case, inputs={"label": fact("the terms")})
        started = await h.runtime.start_traversal(request)
        assert isinstance(started, Started)
        assert isinstance(started.outcome, NeedInput)
        assert started.outcome.prompt.text == "Agree to the terms?"
        done = await h.runtime.deliver_turn(started.traversal_id, h.turn(button="yes"))
        with pytest.raises(ValueError, match="missing"):
            await h.runtime.start_traversal(
                StartRequest(graph="inner@1", case_id=await h.open_case())
            )
    assert isinstance(done, Completed)
    assert done.outcome == "AGREED"
    assert not isinstance(done, Waiting | TraversalBusy)
