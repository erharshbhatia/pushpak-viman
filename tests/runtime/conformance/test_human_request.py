"""Runtime conformance: a request for a person goes only where the root graph allows it: frames above the root are popped, the question or wait is closed with its
timers, the turn is consumed once, and an undeclared graph moves nothing."""

from engine.domain.outcome import Completed, NeedInput
from engine.domain.traversal import TraversalStatus
from engine.runtime.port import HumanRequestNotAllowed
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS


async def test_a_request_leaves_a_subgraph_question_for_the_declared_node(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        started = await h.start("human_nested@1")
        tid = started.traversal_id
        assert isinstance(started.outcome, NeedInput)
        assert len(await h.live_timers(tid)) == 1

        outcome = await h.runtime.request_human(tid, h.turn("a person please"))

        assert isinstance(outcome, Completed)
        assert outcome.outcome == "PERSON"
        assert [m.text for m in outcome.messages] == ["Connecting you to a person."]
        view = await h.runtime.get(tid)
        assert view is not None
        assert [f.graph for f in view.frames] == ["human_nested@1"]
        assert await h.live_timers(tid) == []
        moved = [v for v in await h.visits(tid) if (v.result or {}).get("human_request")]
        assert len(moved) == 1


async def test_the_request_is_idempotent_by_turn(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("human_nested@1")).traversal_id
        turn = h.turn("a person please")

        first = await h.runtime.request_human(tid, turn)
        visits = len(await h.visits(tid))
        again = await h.runtime.request_human(tid, turn)

        assert again == first
        assert len(await h.visits(tid)) == visits


async def test_a_request_at_a_wait_closes_the_wait(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("human_waits@1")).traversal_id
        waiting = await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        assert not isinstance(waiting, NeedInput)
        assert (await h.runtime.get(tid)).status is TraversalStatus.WAITING_EVENT  # type: ignore[union-attr]

        outcome = await h.runtime.request_human(tid, h.turn("get me an agent"))

        assert isinstance(outcome, Completed)
        assert outcome.outcome == "PERSON"
        assert await h.live_timers(tid) == []


async def test_an_undeclared_graph_declines_and_moves_nothing(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("nested@1")).traversal_id
        visits = len(await h.visits(tid))

        outcome = await h.runtime.request_human(tid, h.turn("a person please"))

        assert outcome == HumanRequestNotAllowed(tid)
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.status is TraversalStatus.AWAITING_INPUT
        assert len(view.frames) == 2
        assert len(await h.visits(tid)) == visits
        assert len(await h.live_timers(tid)) == 1
