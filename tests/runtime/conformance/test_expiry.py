"""Runtime conformance: pending questions expire."""

from datetime import timedelta

from engine.domain.outcome import Completed, NeedInput
from engine.domain.timer import TimerPurpose
from engine.domain.traversal import TraversalStatus
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS


async def test_an_unanswered_question_expires_to_the_root_expiry_node_once(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("asks@1")).traversal_id
        await h.runtime.deliver_turn(tid, h.turn("ok"))
        await h.runtime.deliver_turn(tid, h.turn("more"))
        await h.advance(timedelta(minutes=59))
        assert (await h.runtime.get(tid)).status is TraversalStatus.AWAITING_INPUT  # type: ignore[union-attr]
        report = await h.advance(timedelta(minutes=2))
        assert report.timers_fired == 1
        final = h.listener.events[-1].outcome
        assert isinstance(final, Completed)
        assert final.outcome == "EXPIRED"
        assert [m.text for m in final.messages] == ["Your question expired."]
        visits = len(await h.visits(tid))
        await h.advance(timedelta(days=2))
        assert len(await h.visits(tid)) == visits


async def test_an_answered_question_never_expires(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("asks@1")).traversal_id
        await h.runtime.deliver_turn(tid, h.turn("ok"))
        sure = await h.runtime.deliver_turn(tid, h.turn("fine"))
        assert isinstance(sure, NeedInput)
        assert sure.node_id == "sure"
        await h.advance(timedelta(minutes=6))
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.pending_question is not None
        assert view.pending_question.node_id == "sure"
        timers = await h.live_timers(tid)
        assert [(t.node_id, t.purpose) for t in timers] == [("sure", TimerPurpose.PROMPT_EXPIRY)]


async def test_a_node_prompt_ttl_with_a_timeout_edge_follows_it(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("asks@1")).traversal_id
        quick = await h.runtime.deliver_turn(tid, h.turn("ok"))
        assert isinstance(quick, NeedInput)
        assert quick.node_id == "quick"
        assert quick.expires_at == h.clock.now() + timedelta(minutes=5)
        await h.advance(timedelta(minutes=5, seconds=1))
        final = h.listener.events[-1].outcome
        assert isinstance(final, Completed)
        assert final.outcome == "LATE"
        timeout = [v for v in await h.visits(tid) if v.edge_label == "timeout"]
        assert [v.node_id for v in timeout] == ["quick"]


async def test_expiry_inside_a_subgraph_pops_to_the_root_graph(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        started = await h.start("nested@1")
        tid = started.traversal_id
        assert isinstance(started.outcome, NeedInput)
        assert started.outcome.prompt.text == "Agree to outer?"
        assert len((await h.runtime.get(tid)).frames) == 2  # type: ignore[union-attr]
        await h.advance(timedelta(hours=2, seconds=1))
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.outcome == "EXPIRED"
        assert [f.graph for f in view.frames] == ["nested@1"]


async def test_a_reasked_question_gets_a_fresh_expiry(make_harness: HarnessFactory) -> None:
    async with make_harness() as h:
        tid = (await h.start()).traversal_id
        await h.advance(timedelta(hours=23))
        again = await h.runtime.deliver_turn(tid, h.turn("!!"))
        assert isinstance(again, NeedInput)
        assert again.attempt == 2
        assert again.expires_at == h.clock.now() + timedelta(hours=24)
        await h.advance(timedelta(hours=2))
        assert (await h.runtime.get(tid)).status is TraversalStatus.AWAITING_INPUT  # type: ignore[union-attr]
        assert len(await h.live_timers(tid)) == 1
