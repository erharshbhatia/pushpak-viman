"""Runtime conformance: signals (dedupe, early buffering, hints), turns during waits
(the wait stays open with its deadline), and the worker's poll safety net."""

from datetime import timedelta

from engine.domain.outcome import Completed, NeedInput, Waiting
from engine.domain.signal import SignalKind
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.visit import VisitStatus
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import BEHAVIOURS, Harness

EVENT = {"status": "ok"}


async def _waiting(h: Harness) -> TraversalId:
    tid = (await h.start("waits@1")).traversal_id
    outcome = await h.runtime.deliver_turn(tid, h.turn(button="yes"))
    assert isinstance(outcome, Waiting), outcome
    return tid


async def test_an_early_event_is_buffered_until_its_wait_opens(
    make_harness: HarnessFactory,
) -> None:
    """The event arrives while the traversal still asks a question."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("waits@1")).traversal_id
        accepted = await h.signal(
            tid, SignalKind.EVENT, key="cb:1", source="callback", payload=EVENT
        )
        assert not accepted.duplicate
        assert len(await h.pending_signals(tid)) == 1
        outcome = await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        assert isinstance(outcome, Completed)
        assert outcome.outcome == "RECEIVED"
        assert outcome.messages[-1].text == "Received: ok."
        assert await h.pending_signals(tid) == []


async def test_a_duplicate_signal_is_stored_and_consumed_once(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = await _waiting(h)
        first = await h.signal(tid, SignalKind.EVENT, key="cb:1", source="callback", payload=EVENT)
        second = await h.signal(tid, SignalKind.EVENT, key="cb:1", source="callback", payload=EVENT)
        assert (first.duplicate, second.duplicate) == (False, True)
        assert first.signal_id == second.signal_id
        visits = await h.visits(tid)
        view = await h.runtime.get(tid)
    assert [v.node_id for v in visits].count("got_event") == 1
    assert view is not None
    assert view.outcome == "RECEIVED"


async def test_a_hint_detours_and_returns_to_the_same_open_wait(
    make_harness: HarnessFactory,
) -> None:
    """The hint edge keeps the wait (same deadline and timer); the event still ends it."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = await _waiting(h)
        wait_before = await h.open_wait(tid)
        timers_before = await h.live_timers(tid)
        await h.signal(tid, SignalKind.HINT, key="hint:1", source="nudge")
        assert await h.open_wait(tid) == wait_before
        assert await h.live_timers(tid) == timers_before
        hint_outcome = h.listener.events[-1].outcome
        assert isinstance(hint_outcome, Waiting)
        assert [m.response_id for m in hint_outcome.messages] == ["hint_seen"]
        await h.signal(tid, SignalKind.EVENT, key="cb:1", source="callback", payload=EVENT)
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.outcome == "RECEIVED"
        assert await h.open_wait(tid) is None
        assert await h.live_timers(tid) == []


async def test_a_turn_during_a_wait_follows_the_turn_edge_and_keeps_the_deadline(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = await _waiting(h)
        wait_before = await h.open_wait(tid)
        timers_before = await h.live_timers(tid)
        outcome = await h.runtime.deliver_turn(tid, h.turn("any news?"))
        assert isinstance(outcome, Waiting)
        assert [m.text for m in outcome.messages] == ["Still waiting for the confirmation."]
        assert await h.open_wait(tid) == wait_before
        assert await h.live_timers(tid) == timers_before
        await h.advance(timedelta(minutes=59))
        assert (await h.runtime.get(tid)).status is TraversalStatus.WAITING_EVENT  # type: ignore[union-attr]
        await h.advance(timedelta(minutes=2))
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.outcome == "TIMED_OUT"


async def test_a_turn_during_a_wait_without_a_turn_edge_gets_a_status_and_changes_nothing(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        started = await h.start("naps@1")
        tid = started.traversal_id
        assert isinstance(started.outcome, Waiting)
        visits = await h.visits(tid)
        turn = h.turn("are you there?")
        outcome = await h.runtime.deliver_turn(tid, turn)
        assert isinstance(outcome, Waiting)
        assert outcome.node_id == "nap"
        assert outcome.reason == "waiting"
        assert await h.visits(tid) == visits
        assert await h.runtime.deliver_turn(tid, turn) == outcome


async def test_the_event_timeout_fires_at_the_deadline(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = await _waiting(h)
        report = await h.advance(timedelta(hours=1, seconds=1))
        assert report.timers_fired == 1
        final = h.listener.events[-1].outcome
        assert isinstance(final, Completed)
        assert final.outcome == "TIMED_OUT"
        timeout_visit = [v for v in await h.visits(tid) if v.edge_label == "timeout"]
        assert len(timeout_visit) == 1
        assert timeout_visit[0].status is VisitStatus.COMPLETED


async def test_a_signal_for_a_leased_traversal_is_delivered_by_the_worker_poll(
    make_harness: HarnessFactory,
) -> None:
    """While another worker holds the lease the signal only buffers; the 1 s poll delivers it."""
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = await _waiting(h)
        async with h.container.uow_factory() as uow:
            held = await uow.traversals.acquire_lease(
                tid, owner="other", until=h.clock.now() + timedelta(seconds=30), now=h.clock.now()
            )
            await uow.commit()
        assert held is not None
        await h.signal(tid, SignalKind.EVENT, key="cb:1", source="callback", payload=EVENT)
        assert (await h.runtime.get(tid)).status is TraversalStatus.WAITING_EVENT  # type: ignore[union-attr]
        async with h.container.uow_factory() as uow:
            await uow.traversals.release_lease(tid, owner="other", expected_version=held.version)
            await uow.commit()
        report = await h.tick()
        assert report.signal_wakes == 1
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.outcome == "RECEIVED"


async def test_a_signal_nothing_waits_for_stays_pending(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        tid = (await h.start("waits@1")).traversal_id
        await h.signal(tid, SignalKind.EVENT, key="x:1", source="elsewhere")
        outcome = await h.runtime.deliver_turn(tid, h.turn(button="yes"))
        assert isinstance(outcome, Waiting)
        assert [s.signal.source for s in await h.pending_signals(tid)] == ["elsewhere"]
        assert isinstance((await h.runtime.get(tid)).pending_question, NeedInput | None)  # type: ignore[union-attr]
