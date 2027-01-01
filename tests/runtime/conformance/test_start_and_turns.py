"""Runtime conformance, against the `GraphRuntime` port on memory and Postgres:
checkpoint per visit, `deliver_turn` dedupe, one open traversal per case, version pinning,
attempt counting (ID-6)."""

from datetime import timedelta

from engine.domain.outcome import Completed, NeedInput, Waiting
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.visit import VisitStatus
from engine.graph.registry import GraphRegistry
from engine.runtime.port import AlreadyOpen, Started, StartRequest
from tests.graph_fixtures import load_registry
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS, FIXTURES


async def test_every_visit_is_checkpointed_once_in_order(make_harness: HarnessFactory) -> None:
    async with make_harness() as h:
        started = await h.start()
        tid = started.traversal_id
        await h.runtime.deliver_turn(tid, h.turn("Asha"))
        visits = await h.visits(tid)
    assert [v.visit_seq for v in visits] == list(range(1, len(visits) + 1))
    assert [(v.node_id, v.status, v.edge_label) for v in visits] == [
        ("greet", VisitStatus.COMPLETED, "next"),
        ("ask_name", VisitStatus.YIELDED, None),
        ("ask_name", VisitStatus.COMPLETED, "next"),
        ("ask_likes", VisitStatus.YIELDED, None),
    ]


async def test_deliver_turn_twice_returns_the_saved_outcome(make_harness: HarnessFactory) -> None:
    async with make_harness() as h:
        tid = (await h.start()).traversal_id
        turn = h.turn("Asha")
        first = await h.runtime.deliver_turn(tid, turn)
        visits_after_first = len(await h.visits(tid))
        second = await h.runtime.deliver_turn(tid, turn)
        assert second == first
        assert len(await h.visits(tid)) == visits_after_first


async def test_a_case_has_one_open_traversal_per_root_graph(make_harness: HarnessFactory) -> None:
    async with make_harness() as h:
        case = await h.open_case()
        first = await h.start(case_id=case)
        again = await h.runtime.start_traversal(StartRequest(graph="toy_survey@1", case_id=case))
        assert again == AlreadyOpen(first.traversal_id, TraversalStatus.AWAITING_INPUT)
        await h.runtime.cancel(first.traversal_id, "customer left")
        fresh = await h.runtime.start_traversal(StartRequest(graph="toy_survey@1", case_id=case))
        assert isinstance(fresh, Started)
        assert fresh.traversal_id != first.traversal_id


async def test_a_repeated_start_with_the_same_turn_returns_its_saved_outcome(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness() as h:
        case = await h.open_case()
        turn = h.turn("take the survey")
        request = StartRequest(graph="toy_survey@1", case_id=case, turn=turn)
        first = await h.runtime.start_traversal(request)
        second = await h.runtime.start_traversal(request)
        assert isinstance(first, Started)
        assert second == first


async def test_collect_counts_reentries_from_a_business_error_as_attempts(
    make_harness: HarnessFactory,
) -> None:
    """ID-6: routing back to the COLLECT (here a BRANCH standing in for NOT_FOUND) is a new
    attempt with the next retry prompt; past max_attempts it follows `exhausted`."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("asks@1")).traversal_id
        second = await h.runtime.deliver_turn(tid, h.turn("wrong"))
        third = await h.runtime.deliver_turn(tid, h.turn("still wrong"))
        last = await h.runtime.deliver_turn(tid, h.turn("nope"))
    assert isinstance(second, NeedInput)
    assert second.prompt.text == "Code, second try?"
    assert isinstance(third, NeedInput)
    assert third.attempt == 3
    assert isinstance(last, Completed)
    assert last.outcome == "TOO_MANY"


async def test_an_invalid_answer_is_asked_again_with_the_retry_prompt(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness() as h:
        tid = (await h.start()).traversal_id
        again = await h.runtime.deliver_turn(tid, h.turn("!!"))
        assert isinstance(again, NeedInput)
        assert (again.node_id, again.attempt) == ("ask_name", 2)
        assert again.prompt.text == "Please type your name using letters."


async def test_subgraph_frames_push_and_pop_and_its_outcome_selects_the_edge(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness() as h:
        tid = (await h.start()).traversal_id
        await h.runtime.deliver_turn(tid, h.turn("Asha"))
        rating = await h.runtime.deliver_turn(tid, h.turn(button="no"))
        view = await h.runtime.get(tid)
        assert view is not None
        assert [f.graph for f in view.frames] == ["toy_survey@1", "toy_rating@1"]
        assert isinstance(rating, NeedInput)
        assert "the survey" in rating.prompt.text
        skipped = await h.runtime.deliver_turn(tid, h.turn("Skip"))
        assert isinstance(skipped, Waiting)
        view = await h.runtime.get(tid)
        assert view is not None
        assert [f.graph for f in view.frames] == ["toy_survey@1"]
        rate = [v for v in await h.visits(tid) if v.node_id == "rate" and v.edge_label]
        assert rate[0].edge_label == "SKIPPED"


async def test_a_running_traversal_keeps_its_graph_version(make_harness: HarnessFactory) -> None:
    """Publishing v2 does not move a traversal started on v1."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        old = (await h.start("pinned@1")).traversal_id
        v2: GraphRegistry = load_registry(FIXTURES / "pinned_v2")
        h.bundle.graphs.register(v2.require("pinned@2"))
        finished = await h.runtime.deliver_turn(old, h.turn(button="yes"))
        assert isinstance(finished, Completed)
        assert (finished.outcome, finished.messages[0].text) == ("V1", "version one")
        new = await h.start("pinned@2")
        done = await h.runtime.deliver_turn(new.traversal_id, h.turn(button="yes"))
        assert isinstance(done, Completed)
        assert done.outcome == "V2"


async def test_get_returns_the_pending_question_and_none_for_unknown_ids(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness() as h:
        tid = (await h.start()).traversal_id
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.pending_question is not None
        assert view.pending_question.node_id == "ask_name"
        assert await h.runtime.get(TraversalId(h.ids.new())) is None


async def test_cancel_ends_the_traversal_and_its_wait_and_timers(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("waits@1")).traversal_id
        await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        assert await h.open_wait(tid) is not None
        result = await h.runtime.cancel(tid, "no longer needed")
        assert type(result).__name__ == "Cancelled"
        assert await h.open_wait(tid) is None
        assert await h.live_timers(tid) == []
        again = await h.runtime.cancel(tid, "twice")
        assert type(again).__name__ == "AlreadyEnded"
        after = await h.runtime.deliver_turn(tid, h.turn("hello?"))
        assert isinstance(after, Completed)
        assert after.status == "CANCELLED"


async def test_a_question_records_when_it_was_asked(make_harness: HarnessFactory) -> None:
    """The stored prompt carries the walker clock's time of asking."""
    async with make_harness() as h:
        case = await h.open_case()
        started = await h.start(case_id=case)
        asked = await h.traversal_of(case, "toy_survey")
        assert asked.prompt is not None
        assert asked.prompt.asked_at == h.clock.now()
        h.clock.advance(timedelta(minutes=3))
        await h.runtime.deliver_turn(started.traversal_id, h.turn("Asha"))
        next_question = await h.traversal_of(case, "toy_survey")
    assert next_question.prompt is not None
    assert next_question.prompt.asked_at == h.clock.now()
