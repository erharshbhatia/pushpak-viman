"""The worker's wake span: opened only for a wake with work, with its cause, the
user and channel of the conversation, and the turn it follows."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from engine.domain.case import CaseId
from engine.domain.clock import FrozenClock
from engine.domain.conversation import ContactInfo
from engine.domain.errors import WriteInFlight
from engine.domain.ids import IdGenerator
from engine.domain.outcome import Completed, Waiting
from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.domain.wait import WaitKind
from engine.observability.tracing import SpanHandle, SpanKind, SpanSpec
from engine.persistence.ports.errors import LeaseLost
from engine.runtime.durable.wake_loop import WakeLoop
from engine.runtime.durable.wake_trace import WakeTrace
from engine.runtime.port import (
    ConversationView,
    GraphsNotLoaded,
    TraversalBusy,
    WakeTrigger,
)
from tests.runtime.harness import harness
from tests.runtime.test_tracing_spans import Opened, RecordingTracer

NOW = datetime(2026, 12, 16, tzinfo=UTC)
CASE = UUID(int=7)
CONVERSATION = UUID(int=8)
TURN = UUID(int=9)
TIMER = UUID(int=10)
TASK = UUID(int=11)


class ClosingTracer(RecordingTracer):
    """Also records what each span was closed with: an exception type, or None."""

    def __init__(self) -> None:
        super().__init__()
        self.closed_with: list[type[BaseException] | None] = []

    @contextmanager
    def span(self, spec: SpanSpec) -> Iterator[SpanHandle]:
        try:
            with super().span(spec) as handle:
                yield handle
        except BaseException as error:
            self.closed_with.append(type(error))
            raise
        else:
            self.closed_with.append(None)


def _traversal(*, origin: UUID | None = CONVERSATION) -> Traversal:
    return Traversal(
        id=TraversalId(UUID(int=1)),
        tenant_id="default",
        case_id=CaseId(CASE),
        graph_id="g",
        graph_version=3,
        status=TraversalStatus.WAITING_EVENT,
        frames=(Frame(graph_id="g", graph_version=3, cursor="wait", ctx={}, inputs={}),),
        version=1,
        created_at=NOW,
        updated_at=NOW,
        origin_conversation_id=origin,
    )


def _signal(number: int, kind: SignalKind, key: str, **fields: object) -> StoredSignal:
    return StoredSignal(
        signal_id=UUID(int=number),
        tenant_id="default",
        traversal_id=UUID(int=1),
        signal=Signal(kind=kind, dedupe_key=key, **fields),  # type: ignore[arg-type]
        received_at=NOW,
    )


def _waiting() -> Waiting:
    return Waiting(node_id="wait", wait_kind=WaitKind.EVENT, reason="waiting")


def _final(record: Opened) -> dict[str, object]:
    merged: dict[str, object] = {}
    for update in record.handle.updates:
        merged.update(update.get("metadata") or {})  # type: ignore[call-overload]
    return merged


def test_a_wake_with_nothing_to_do_opens_no_span() -> None:
    tracer = RecordingTracer()
    with WakeTrace(tracer, _traversal(), WakeTrigger.SIGNAL) as watch:
        watch.offered([_signal(20, SignalKind.EVENT, "pay:1", source="pay")])
        watch.finish(_waiting(), visits=0)
    assert tracer.opened == []


def test_the_span_names_the_signals_the_wake_consumed_and_never_their_payload() -> None:
    tracer = RecordingTracer()
    event = _signal(20, SignalKind.EVENT, "pay:evt-1", source="pay", payload={"amount": "500"})
    timer = _signal(
        21,
        SignalKind.TIMER_FIRED,
        f"timer:{TIMER}",
        payload={"timer_id": str(TIMER), "node_id": "wait", "purpose": "WAIT_DEADLINE"},
    )
    release = _signal(22, SignalKind.AGENT_RELEASE, f"release:{TASK}")
    unread = _signal(23, SignalKind.HINT, "hint:1", source="hint")
    with WakeTrace(tracer, _traversal(), WakeTrigger.SIGNAL) as watch:
        watch.offered([event, timer, release, unread])
        watch.working()
        watch.working()
        watch.consumed([event.signal_id, timer.signal_id, release.signal_id, UUID(int=99)])
        watch.finish(_waiting(), visits=2)

    (span,) = tracer.of(SpanKind.WAKE)
    metadata = _final(span)
    assert metadata["signals"] == 4
    assert metadata["signal_kinds"] == "EVENT,TIMER_FIRED,AGENT_RELEASE"
    assert metadata["signal_sources"] == "pay"
    assert metadata["signal_dedupe_keys"] == f"pay:evt-1,timer:{TIMER},release:{TASK}"
    assert metadata["signal_id"] == str(event.signal_id)
    assert metadata["timer_id"] == str(TIMER)
    assert metadata["timer_purpose"] == "WAIT_DEADLINE"
    assert metadata["task_id"] == str(TASK)
    assert metadata["visits"] == 2
    assert "noop" not in metadata
    assert "500" not in str(metadata)
    assert span.handle.updates[-1]["error"] is None


def test_the_span_carries_the_user_the_channel_and_the_turn_it_follows() -> None:
    tracer = RecordingTracer()
    contact = ContactInfo(id=UUID(int=5), channel="whatsapp", user_key="445550000001")
    with WakeTrace(tracer, _traversal(), WakeTrigger.TIMER) as watch:
        watch.conversation(ConversationView({}, contact=contact, last_turn_id=TURN))
        watch.working()
        watch.finish(_waiting(), visits=1)

    spec = tracer.of(SpanKind.WAKE)[0].spec
    assert spec.name == "wake:timer"
    assert spec.session_id == str(CONVERSATION)
    assert spec.user_key == "445550000001"
    assert spec.tags == ("graph:g@3", "channel:whatsapp")
    assert spec.metadata["origin_turn_id"] == str(TURN)
    assert spec.metadata["case_id"] == str(CASE)
    assert spec.origin_trace_key == str(TURN), "the turn's own trace key, so the ids match"


def test_a_traversal_started_outside_a_conversation_is_grouped_by_its_case() -> None:
    tracer = RecordingTracer()
    with WakeTrace(tracer, _traversal(origin=None), WakeTrigger.RECOVERY) as watch:
        watch.working()
        watch.finish(_waiting(), visits=1)

    spec = tracer.of(SpanKind.WAKE)[0].spec
    assert spec.session_id == f"case:{CASE}"
    assert spec.user_key is None
    assert spec.origin_trace_key is None
    assert "origin_turn_id" not in spec.metadata


def test_a_wake_that_fails_without_a_visit_still_leaves_a_span_marked_noop() -> None:
    tracer = RecordingTracer()
    with WakeTrace(tracer, _traversal(), WakeTrigger.RECOVERY) as watch:
        watch.finish(Completed(status="FAILED", reason="WAKE_FAILED_REPEATEDLY"), visits=0)

    (span,) = tracer.of(SpanKind.WAKE)
    last = span.handle.updates[-1]
    assert last["error"] == "TRAVERSAL_FAILED"
    assert last["error_detail"] == "WAKE_FAILED_REPEATEDLY"
    assert last["tags"] == ("failed",)
    assert _final(span)["noop"] is True


def test_a_wake_that_raises_before_any_work_leaves_a_span_and_the_error_propagates() -> None:
    tracer = RecordingTracer()
    with (
        pytest.raises(RuntimeError, match="database"),
        WakeTrace(tracer, _traversal(), WakeTrigger.SIGNAL),
    ):
        raise RuntimeError("database is down")
    assert len(tracer.of(SpanKind.WAKE)) == 1


def test_a_tracer_that_cannot_open_the_span_does_not_stop_the_wake() -> None:
    class Broken:
        def span(self, spec: object) -> object:
            raise RuntimeError("tracer is broken")

    with WakeTrace(Broken(), _traversal(), WakeTrigger.SIGNAL) as watch:  # type: ignore[arg-type]
        watch.working()
        watch.consumed([UUID(int=1)])
        watch.finish(_waiting(), visits=1)


async def test_a_timer_wake_is_one_span_with_its_timer_and_an_echoed_wake_adds_none(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """The timer's own wake visits; the notification it sent wakes the traversal again on
    the next tick, finds nothing to do, and leaves no trace."""
    tracer = RecordingTracer()
    async with harness(frozen_clock, seeded_ids, tracer=tracer) as h:
        started = await h.start()
        await h.runtime.deliver_turn(started.traversal_id, h.turn("Asha"))
        await h.runtime.deliver_turn(started.traversal_id, h.turn(button="yes"))
        await h.runtime.deliver_turn(started.traversal_id, h.turn("5"))
        await h.advance(timedelta(seconds=11))
        wakes = tracer.of(SpanKind.WAKE)
        await h.runtime.wake(started.traversal_id, WakeTrigger.SIGNAL)
        await h.tick()
        traversal = await h.traversal(started.traversal_id)

    assert [wake.spec.name for wake in wakes] == ["wake:timer"]
    assert tracer.of(SpanKind.WAKE) == wakes, "wakes with nothing to do open no span"
    wake = wakes[0]
    metadata = _final(wake)
    assert metadata["signal_kinds"] == "TIMER_FIRED"
    assert UUID(str(metadata["timer_id"]))
    assert metadata["signal_dedupe_keys"] == f"timer:{metadata['timer_id']}"
    assert int(str(metadata["visits"])) >= 1
    assert wake.spec.session_id == f"case:{traversal.case_id}"
    visits = [v for v in tracer.of(SpanKind.VISIT) if "wake:timer" in v.open_stack]
    assert visits, "the wake's visits nest under its span"


# --- stops that are no fault of the traversal, and a watch that must never raise ------------

NOT_FAULTS = [
    LeaseLost("another worker took the lease"),
    TraversalBusy("the traversal is being advanced"),
    GraphsNotLoaded("graph g@3 is not loaded yet"),
    WriteInFlight("a write is still in flight"),
]


def _work_then_raise(tracer: RecordingTracer, error: Exception) -> None:
    with WakeTrace(tracer, _traversal(), WakeTrigger.SIGNAL) as watch:
        watch.working()
        raise error


@pytest.mark.parametrize("stop", NOT_FAULTS, ids=lambda stop: type(stop).__name__)
def test_a_wake_stopped_before_any_work_for_no_fault_of_its_own_opens_no_span(
    stop: Exception,
) -> None:
    tracer = RecordingTracer()
    with pytest.raises(type(stop)), WakeTrace(tracer, _traversal(), WakeTrigger.SIGNAL):
        raise stop
    assert tracer.opened == []


@pytest.mark.parametrize("stop", NOT_FAULTS, ids=lambda stop: type(stop).__name__)
def test_a_working_wake_stopped_for_no_fault_of_its_own_closes_its_span_without_an_error(
    stop: Exception,
) -> None:
    tracer = ClosingTracer()
    with pytest.raises(type(stop)):
        _work_then_raise(tracer, stop)

    (span,) = tracer.of(SpanKind.WAKE)
    assert tracer.closed_with == [None], "the span closes, and not as a failure"
    assert _final(span) == {"interrupted": type(stop).__name__}
    assert all(not update.get("error") for update in span.handle.updates)


def test_a_wake_that_really_fails_still_closes_its_span_with_the_exception() -> None:
    tracer = ClosingTracer()
    with pytest.raises(RuntimeError):
        _work_then_raise(tracer, RuntimeError("database is down"))
    assert tracer.closed_with == [RuntimeError]


def test_a_cause_that_cannot_be_built_never_fails_the_wake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_self: WakeTrace) -> dict[str, object]:
        raise TypeError("a signal of a shape nobody expected")

    monkeypatch.setattr(WakeTrace, "_cause", broken)
    tracer = ClosingTracer()
    with WakeTrace(tracer, _traversal(), WakeTrigger.SIGNAL) as watch:
        watch.working()
        watch.finish(_waiting(), visits=1)
    assert tracer.closed_with == [None]


def test_no_watch_call_raises_whatever_it_is_given() -> None:
    tracer = ClosingTracer()
    with WakeTrace(tracer, _traversal(), WakeTrigger.SIGNAL) as watch:
        watch.conversation(object())  # type: ignore[arg-type]
        watch.offered([object()])  # type: ignore[list-item]
        watch.consumed([[]])  # type: ignore[list-item]
        watch.working()
        watch.finish(object(), visits=1)  # type: ignore[arg-type]
    assert tracer.closed_with == [None]


def test_a_span_that_fails_to_close_does_not_replace_the_wake_s_own_result() -> None:
    class FailsOnClose(RecordingTracer):
        @contextmanager
        def span(self, spec: SpanSpec) -> Iterator[SpanHandle]:
            with super().span(spec) as handle:
                yield handle
            raise RuntimeError("the exporter broke")

    with WakeTrace(FailsOnClose(), _traversal(), WakeTrigger.SIGNAL) as watch:
        watch.working()
        watch.finish(_waiting(), visits=1)


async def test_a_wake_that_loses_its_lease_is_not_an_error_trace(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracer = RecordingTracer()
    async with harness(frozen_clock, seeded_ids, tracer=tracer) as h:
        started = await h.start()
        before = len(tracer.opened)

        async def lost(*_args: object, **_kwargs: object) -> None:
            raise LeaseLost("another worker took the lease")

        monkeypatch.setattr(WakeLoop, "run", lost)
        with pytest.raises(LeaseLost):
            await h.runtime.wake(started.traversal_id, WakeTrigger.SIGNAL)
    assert tracer.opened[before:] == []
