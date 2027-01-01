"""Runtime conformance: walking back into a keyed event wait.

A hint detour keeps the wait open. Walking back for the same key resumes it (same deadline,
buffered signals); walking back for another key opens a new wait, so an event left over for
the earlier key never ends it."""

from datetime import timedelta

from engine.domain.outcome import Completed, NeedInput, Waiting
from engine.domain.signal import Signal, SignalKind
from engine.domain.timer import Timer, TimerPurpose
from engine.domain.traversal import TraversalId
from engine.expr.unknown import Value
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import FIXTURES, Harness

REKEYED = FIXTURES / "rekeyed"


async def _keyed(
    h: Harness,
    tid: TraversalId,
    kind: SignalKind,
    key: str,
    payload: dict[str, Value] | None = None,
) -> None:
    source = "callback" if kind is SignalKind.EVENT else "nudge"
    signal = Signal(
        kind=kind,
        dedupe_key=f"{source}:{key}",
        source=source,
        payload=payload or {},
        correlation_key=key,
    )
    await h.runtime.signal(tid, signal)


async def _wait_timers(h: Harness, tid: TraversalId) -> list[Timer]:
    return [t for t in await h.live_timers(tid) if t.purpose is TimerPurpose.TIMEOUT]


async def _detoured(h: Harness) -> TraversalId:
    """Waiting for `ref-1`, then its hint takes the detour to a question; the wait stays open."""
    started = await h.start("rekey@1")
    assert isinstance(started.outcome, Waiting), started.outcome
    tid = started.traversal_id
    await _keyed(h, tid, SignalKind.HINT, "ref-1")
    assert isinstance(h.listener.events[-1].outcome, NeedInput)
    return tid


async def test_walking_back_for_another_key_opens_a_new_wait_the_old_event_cannot_end(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=REKEYED) as h:
        tid = await _detoured(h)
        first_wait = await h.open_wait(tid)
        first_timers = await _wait_timers(h, tid)
        assert first_wait is not None
        assert first_wait.event_key == "ref-1"
        # The event for ref-1 arrives while the question is pending: it stays in the mailbox.
        await _keyed(h, tid, SignalKind.EVENT, "ref-1", {"status": "first"})
        assert len(await h.pending_signals(tid)) == 1

        await h.advance(timedelta(minutes=30))
        outcome = await h.runtime.deliver_turn(tid, h.turn(button="yes"))

        assert isinstance(outcome, Waiting), outcome
        second_wait = await h.open_wait(tid)
        assert second_wait is not None
        assert second_wait.event_key == "ref-2"
        assert second_wait.deadline_at == h.clock.now() + timedelta(hours=1)
        timers = await _wait_timers(h, tid)
        assert len(timers) == 1
        assert timers[0].timer_id not in {t.timer_id for t in first_timers}
        assert timers[0].due_at == second_wait.deadline_at
        stale = await h.pending_signals(tid)
        assert [s.signal.correlation_key for s in stale] == ["ref-1"]

        await _keyed(h, tid, SignalKind.EVENT, "ref-2", {"status": "second"})
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.outcome == "RECEIVED"
        final = h.listener.events[-1].outcome
        assert isinstance(final, Completed)
        assert final.messages[-1].text == "Received: second."
        assert await h.open_wait(tid) is None
        assert await h.live_timers(tid) == []


async def test_walking_back_for_the_same_key_resumes_the_open_wait(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=REKEYED) as h:
        tid = await _detoured(h)
        wait_before = await h.open_wait(tid)
        timers_before = await _wait_timers(h, tid)

        await h.advance(timedelta(minutes=30))
        outcome = await h.runtime.deliver_turn(tid, h.turn(button="no"))

        assert isinstance(outcome, Waiting), outcome
        assert await h.open_wait(tid) == wait_before
        assert await _wait_timers(h, tid) == timers_before
        await _keyed(h, tid, SignalKind.EVENT, "ref-1", {"status": "first"})
        view = await h.runtime.get(tid)
        assert view is not None
        assert view.outcome == "RECEIVED"


async def test_walking_back_for_the_same_key_takes_its_buffered_event(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=REKEYED) as h:
        tid = await _detoured(h)
        await _keyed(h, tid, SignalKind.EVENT, "ref-1", {"status": "first"})

        outcome = await h.runtime.deliver_turn(tid, h.turn(button="no"))

        assert isinstance(outcome, Completed), outcome
        assert outcome.outcome == "RECEIVED"
        assert outcome.messages[-1].text == "Received: first."
        assert await h.pending_signals(tid) == []
