"""Spans at the runtime and conversation seams, with a recording tracer."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from types import SimpleNamespace

from engine.conversation.dispatch import _close_route
from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Control, Reading
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.clock import FrozenClock
from engine.domain.ids import IdGenerator
from engine.observability.trace_ids import current_trace_ids
from engine.observability.tracing import SpanHandle, SpanKind, SpanSpec
from engine.runtime.port import TraversalBusy
from tests.conversation.harness import chat_harness, choice
from tests.runtime.harness import harness

HELP = Reading(control=Control.HELP)


@dataclass
class Handle:
    updates: list[dict[str, object]] = field(default_factory=list)

    def update(self, **kwargs: object) -> None:
        self.updates.append(kwargs)


@dataclass
class Opened:
    spec: SpanSpec
    open_stack: tuple[str, ...]
    ids: dict[str, object]
    handle: Handle


class RecordingTracer:
    def __init__(self) -> None:
        self.opened: list[Opened] = []
        self._stack: list[str] = []

    @contextmanager
    def span(self, spec: SpanSpec) -> Iterator[SpanHandle]:
        record = Opened(
            spec, tuple(self._stack), dict(current_trace_ids().as_log_fields()), Handle()
        )
        self.opened.append(record)
        self._stack.append(spec.name)
        try:
            yield record.handle
        finally:
            self._stack.pop()

    async def aclose(self) -> None:
        return None

    def of(self, kind: SpanKind) -> list[Opened]:
        return [record for record in self.opened if record.spec.kind is kind]


async def test_visits_and_wakes_open_spans_with_bound_ids(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with harness(frozen_clock, seeded_ids, tracer=tracer) as h:
        started = await h.start()
        await h.runtime.deliver_turn(started.traversal_id, h.turn("Asha"))
        await h.runtime.deliver_turn(started.traversal_id, h.turn(button="yes"))
        await h.runtime.deliver_turn(started.traversal_id, h.turn("5"))
        await h.advance(timedelta(seconds=11))

    visits = tracer.of(SpanKind.VISIT)
    assert visits
    first = visits[0]
    assert first.spec.metadata["node_type"]
    assert first.ids["node_id"] == first.spec.metadata["node_id"]
    assert first.ids["visit_seq"] == first.spec.metadata["visit_seq"]
    assert first.ids["traversal_id"] == str(started.traversal_id)
    assert first.handle.updates
    assert "status" in first.handle.updates[-1]["metadata"]  # type: ignore[operator]
    assert tracer.of(SpanKind.WAKE), "the timer wake opens a root span"
    for wake in tracer.of(SpanKind.WAKE):
        assert wake.spec.trace_key
        assert wake.spec.metadata["traversal_id"]


async def test_handle_turn_opens_a_root_span_with_session_user_and_text(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        reply = await chat.say("hello")

    turns = tracer.of(SpanKind.TURN)
    assert len(turns) == 1
    spec = turns[0].spec
    assert spec.session_id == str(reply.conversation_id)
    assert spec.trace_key == str(reply.turn_id)
    assert spec.user_key
    assert spec.input == "hello"
    assert "channel:cli" in spec.tags
    assert turns[0].ids["turn_id"] == str(reply.turn_id)


async def test_a_failed_turn_marks_the_turn_span_as_an_error_and_still_apologises(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    """The failure is swallowed into an apology reply, so the span is flagged where it is
    caught: type and detail apart (the tracer decides whether the detail is sent)."""
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        reply = await chat.say("some free text nobody can read", msg_id="failing")
        again = await chat.say("some free text nobody can read", msg_id="failing")

    assert any("had a problem with that message" in (m.context_text or "") for m in reply.messages)
    first, repeat = tracer.of(SpanKind.TURN)
    failure = next(update for update in first.handle.updates if update.get("error"))
    assert failure["error"] == "NoReadingQueued"
    assert isinstance(failure["error_detail"], str)
    assert failure["metadata"] == {"failed": True, "failed_turn_id": str(reply.turn_id)}
    assert failure["tags"] == ("failed",)
    # The repeat delivery of the failed turn is not an error itself, but is still filterable.
    assert again.duplicate
    assert not any(update.get("error") for update in repeat.handle.updates)
    assert repeat.handle.updates[-1]["metadata"]["failure"] == "NoReadingQueued"  # type: ignore[index]
    assert "failed" in repeat.handle.updates[-1]["tags"]  # type: ignore[operator]


async def test_a_handled_turn_is_tagged_with_its_action_and_is_not_an_error(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        await chat.say("menu", reading=HELP)

    updates = tracer.of(SpanKind.TURN)[0].handle.updates
    assert not any(update.get("error") for update in updates)
    final = updates[-1]
    action = final["metadata"]["action"]  # type: ignore[index]
    assert action
    assert final["tags"] == (f"action:{action}",)
    assert final["metadata"]["failure"] is None  # type: ignore[index]


# --- routing, conversation start, call ids and phase timings --------------------------------


def _last_metadata(record: Opened) -> dict[str, object]:
    merged: dict[str, object] = {}
    for update in record.handle.updates:
        metadata = update.get("metadata")
        if isinstance(metadata, dict):
            merged.update(metadata)
    return merged


async def test_dispatch_opens_one_route_span_under_the_turn_that_says_what_was_started(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        started = await chat.say(button=intent_payload("TOY_PAY"))
        await chat.say("menu", reading=HELP)

    assert started.understanding is not None
    start, menu = tracer.of(SpanKind.ROUTE)
    assert start.open_stack == ("turn",)
    assert start.spec.metadata["action"] == "Start"
    assert start.spec.metadata["intent"] == "TOY_PAY"
    assert start.spec.metadata["rule"]
    closing = _last_metadata(start)
    assert closing["outcome"] == "started"
    assert closing["traversal_id"] == started.understanding.target_traversal_id
    assert str(closing["graph"]).startswith(f"{started.understanding.target_graph}@")
    assert not any(update.get("error") for update in start.handle.updates)
    # The visits of the run it started nest under the route span.
    assert any(v.open_stack[:2] == ("turn", "route") for v in tracer.of(SpanKind.VISIT))
    # A reply the conversation gives itself is a route too, with nothing started.
    assert menu.spec.metadata["action"] == "Help"
    assert _last_metadata(menu)["outcome"] in {"replied", "resumed"}

    turn = _last_metadata(tracer.of(SpanKind.TURN)[0])
    assert turn["intent"] == "TOY_PAY"
    assert turn["target_graph"] == started.understanding.target_graph
    assert turn["target_traversal_id"] == started.understanding.target_traversal_id


async def test_a_delivery_the_runtime_refuses_is_an_error_on_the_route_span(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        started = await chat.say(button=intent_payload("TOY_PAY"))
        assert started.understanding is not None

        async def busy(*_: object, **__: object) -> None:
            raise TraversalBusy("held")

        dispatcher = chat.engine.handle_turn._dispatcher
        dispatcher._runtime = _Refusing(dispatcher._runtime, busy)  # type: ignore[assignment]
        await chat.say(button=choice(started.messages, "UPI"))

    route = tracer.of(SpanKind.ROUTE)[-1]
    failed = next(update for update in route.handle.updates if update.get("error"))
    assert failed["error"] == "deliver_failed"
    closing = _last_metadata(route)
    assert closing["outcome"] == "deliver_failed"
    assert closing["error_type"] == "TraversalBusy"


class _Refusing:
    """A runtime whose `deliver_turn` is replaced; everything else is the real one."""

    def __init__(self, inner: object, deliver_turn: object) -> None:
        self._inner = inner
        self.deliver_turn = deliver_turn

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)


async def test_a_conversation_start_is_a_root_span_with_the_session_and_user(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        opened = await chat.start()

    (opening,) = tracer.of(SpanKind.OPENING)
    assert opening.open_stack == ()
    assert opening.spec.name == "conversation_start"
    assert opening.spec.session_id == str(opened.conversation_id)
    assert opening.spec.user_key
    assert "channel:cli" in opening.spec.tags
    assert opening.ids["conversation_id"] == str(opened.conversation_id)
    closing = _last_metadata(opening)
    assert closing == {"queued": False, "messages": len(opened.messages)}
    # The customer-context read it starts belongs to this trace, not to one of its own.
    context = [s for s in tracer.of(SpanKind.TOOL) if s.spec.name == "customer_context"]
    assert context
    assert context[0].open_stack == ("conversation_start",)


async def test_the_turn_span_carries_the_channel_ids_and_the_time_per_phase(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        chat.reader.readings.append(HELP)
        await chat.engine.handle_turn(
            InboundMessage(
                channel="cli",
                user_key="+15550100",
                channel_msg_id="call-turn-1",
                text="menu",
                trace={
                    "call_id": "CA123",
                    "message_id": "m-1",
                    "correlation_id": "corr-9",
                    "language": "hi",
                    "kafka.offset": 7,
                    "voice.sttMs": 180,
                },
            )
        )

    turn = tracer.of(SpanKind.TURN)[0]
    for name, value in {
        "call_id": "CA123",
        "message_id": "m-1",
        "correlation_id": "corr-9",
        "language": "hi",
        "kafka.offset": 7,
        "voice.sttMs": 180,
    }.items():
        assert turn.spec.metadata[name] == value
    assert "call:CA123" in turn.spec.tags
    assert turn.ids["correlation_id"] == "corr-9"
    closing = _last_metadata(turn)
    for phase in ("load", "reading", "dispatch", "save"):
        spent = closing[f"phase.{phase}_ms"]
        assert isinstance(spent, int)
        assert spent >= 0


async def test_a_turn_without_channel_ids_has_no_call_tag(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    tracer = RecordingTracer()
    async with chat_harness(frozen_clock, seeded_ids, tracer=tracer) as chat:
        await chat.start()
        await chat.say("menu", reading=HELP)

    turn = tracer.of(SpanKind.TURN)[0]
    assert turn.spec.tags == ("channel:cli",)
    assert "correlation_id" not in turn.ids


def test_closing_the_route_span_never_raises_into_the_turn() -> None:
    """It runs in dispatch's `finally`: a failure there must not replace the turn's own
    exception, nor fail a turn that worked."""

    class Broken:
        def update(self, **_kwargs: object) -> None:
            raise RuntimeError("the tracer broke")

    progress = SimpleNamespace(route={}, touched=None, open={}, messages=[], menu_shown=False)
    _close_route(Broken(), progress)  # type: ignore[arg-type]
    _close_route(Handle(), object())  # type: ignore[arg-type]
