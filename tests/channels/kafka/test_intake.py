"""Kafka intake with a fake broker: commit after the turn, skip the unreadable, retry failures."""

import asyncio
import json
from collections.abc import Mapping

import pytest

from engine.channels.kafka.broker import BrokerRecord
from engine.channels.kafka.contract import MappingError
from engine.channels.kafka.intake import KafkaIntake
from engine.conversation.turn_gateway import InboundMessage
from engine.observability.tracing import SpanKind, Tracer
from tests.runtime.test_tracing_spans import RecordingTracer

CHANNELS = {"WHATSAPP": "whatsapp"}
GOOD = json.dumps(
    {
        "messageId": "0b2f3c4d-1111-4222-8333-444455556666",
        "userId": "11111111-2222-4333-8444-555566667777",
        "channel": "WHATSAPP",
        "address": "915550000001",
        "content": {"type": "TEXT", "text": "hello"},
        "mobileNumber": "915550000001",
    }
).encode()


def _record(offset: int, value: bytes | None = GOOD) -> BrokerRecord:
    headers: Mapping[str, bytes] = {"eventType": b"message.inbound"}
    return BrokerRecord("turn.inbound", 0, offset, "k", value, headers)


class FakeConsumer:
    def __init__(self, records: list[BrokerRecord]) -> None:
        self._records = records
        self.committed: list[int] = []

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def next_record(self, timeout_s: float) -> BrokerRecord | None:
        await asyncio.sleep(0)
        return self._records.pop(0) if self._records else None

    async def commit(self, record: BrokerRecord) -> None:
        self.committed.append(record.offset)


class FakeProducer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, bytes, Mapping[str, bytes]]] = []
        self.fail = False

    async def send(
        self, topic: str, *, key: str, value: bytes, headers: Mapping[str, bytes]
    ) -> None:
        if self.fail:
            raise ConnectionError("down")
        self.sent.append((topic, key, value, headers))

    async def stop(self) -> None: ...


def _intake(
    consumer: FakeConsumer,
    handled: list[InboundMessage],
    fail_times: int = 0,
    dead_letter: FakeProducer | None = None,
    tracer: Tracer | None = None,
) -> KafkaIntake:
    failures = [fail_times]

    async def handle(message: InboundMessage) -> object:
        if failures[0] > 0:
            failures[0] -= 1
            raise ConnectionError("db down")
        handled.append(message)
        return None

    return KafkaIntake(
        consumer=consumer,
        handle=handle,
        channel_map=CHANNELS,
        backoff_max_s=0.001,
        max_attempts=3,
        dead_letter=dead_letter,
        dead_letter_topic="turn.dead",
        tracer=tracer,
    )


@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    real = asyncio.sleep

    async def quick(_: float) -> None:
        await real(0)

    monkeypatch.setattr("engine.channels.kafka.intake.asyncio.sleep", quick)


async def test_the_offset_is_committed_after_the_turn_is_handled() -> None:
    consumer = FakeConsumer([])
    handled: list[InboundMessage] = []
    order: list[str] = []
    intake = _intake(consumer, handled)
    original = consumer.commit

    async def commit(record: BrokerRecord) -> None:
        order.append(f"commit:{len(handled)}")
        await original(record)

    consumer.commit = commit  # type: ignore[method-assign]
    assert await intake.process(_record(5))
    assert consumer.committed == [5]
    assert order == ["commit:1"]
    assert handled[0].text == "hello"


async def test_unreadable_and_unsupported_records_are_committed_and_skipped() -> None:
    consumer = FakeConsumer([])
    handled: list[InboundMessage] = []
    intake = _intake(consumer, handled)
    await intake.process(_record(1, b"garbage"))
    await intake.process(_record(2, None))
    assert consumer.committed == [1, 2]
    assert handled == []


async def test_a_transient_failure_is_retried_and_committed_once_it_succeeds() -> None:
    consumer = FakeConsumer([])
    handled: list[InboundMessage] = []
    intake = _intake(consumer, handled, fail_times=2)
    assert await intake.process(_record(9))
    assert len(handled) == 1
    assert consumer.committed == [9]


async def test_a_record_that_keeps_failing_is_dead_lettered_after_max_attempts() -> None:
    consumer = FakeConsumer([])
    handled: list[InboundMessage] = []
    producer = FakeProducer()
    intake = _intake(consumer, handled, fail_times=10**6, dead_letter=producer)
    assert await intake.process(_record(4))
    assert handled == []
    assert consumer.committed == [4]
    ((topic, key, value, headers),) = producer.sent
    assert (topic, key, value) == ("turn.dead", "k", GOOD)
    assert headers["deadLetterReason"] == b"ConnectionError after 3 attempts"
    assert headers["eventType"] == b"message.inbound"


async def test_a_deterministic_error_is_dead_lettered_without_retrying() -> None:
    consumer = FakeConsumer([])
    calls: list[int] = []

    async def handle(message: InboundMessage) -> object:
        calls.append(1)
        raise MappingError("bad mapping")

    producer = FakeProducer()
    intake = KafkaIntake(
        consumer=consumer,
        handle=handle,
        channel_map=CHANNELS,
        max_attempts=5,
        dead_letter=producer,
        dead_letter_topic="turn.dead",
    )
    assert await intake.process(_record(6))
    assert calls == [1]
    assert consumer.committed == [6]
    assert len(producer.sent) == 1


async def test_unsupported_records_are_dead_lettered_and_a_broken_dead_letter_does_not_block() -> (
    None
):
    consumer = FakeConsumer([])
    producer = FakeProducer()
    intake = _intake(consumer, [], dead_letter=producer)
    await intake.process(_record(1, b"garbage"))
    assert producer.sent[0][3]["deadLetterReason"] == b"body does not match the inbound contract"
    producer.fail = True
    await intake.process(_record(2, b"garbage"))
    assert consumer.committed == [1, 2]


async def test_stopping_while_a_turn_keeps_failing_commits_nothing() -> None:
    consumer = FakeConsumer([])
    intake = _intake(consumer, [], fail_times=10**6)
    stop = asyncio.Event()
    stop.set()
    assert not await intake.process(_record(3), stop)
    assert consumer.committed == []


async def test_run_loops_until_stopped_and_processes_in_order() -> None:
    consumer = FakeConsumer([_record(1), _record(2)])
    handled: list[InboundMessage] = []
    intake = _intake(consumer, handled)
    stop = asyncio.Event()
    task = asyncio.create_task(intake.run(stop))
    while len(consumer.committed) < 2:  # noqa: ASYNC110 - polling a fake
        await asyncio.sleep(0)
    stop.set()
    await task
    assert consumer.committed == [1, 2]


@pytest.mark.parametrize("error_type", [ValueError, TypeError, KeyError, LookupError])
async def test_handling_bugs_are_retried(error_type: type[Exception]) -> None:
    consumer = FakeConsumer([])
    calls: list[int] = []

    async def handle(message: InboundMessage) -> object:
        calls.append(1)
        if len(calls) < 3:
            raise error_type("private content must not be logged")
        return None

    intake = KafkaIntake(consumer=consumer, handle=handle, channel_map=CHANNELS)
    assert await intake.process(_record(1))
    assert calls == [1, 1, 1]
    assert consumer.committed == [1]


@pytest.mark.parametrize("value", [GOOD, b"garbage"])
async def test_commit_failure_does_not_stop_the_loop(value: bytes) -> None:
    stop = asyncio.Event()

    class RebalancingConsumer(FakeConsumer):
        async def commit(self, record: BrokerRecord) -> None:
            if record.offset == 1:
                raise ConnectionError("private content")
            await super().commit(record)
            stop.set()

    consumer = RebalancingConsumer([_record(1, value), _record(2)])
    handled: list[InboundMessage] = []
    await _intake(consumer, handled).run(stop)
    assert consumer.committed == [2]
    assert len(handled) == (2 if value == GOOD else 1)


async def test_a_call_event_is_committed_without_a_turn_or_a_dead_letter() -> None:
    consumer = FakeConsumer([])
    producer = FakeProducer()
    handled: list[InboundMessage] = []
    intake = _intake(consumer, handled, dead_letter=producer)
    for offset, event in enumerate((b"call.started", b"call.ended", b"message.played"), start=1):
        record = BrokerRecord(
            "turn.inbound", 0, offset, "k", b'{"callId":"c-1"}', {"eventType": event}
        )
        assert await intake.process(record)

    assert consumer.committed == [1, 2, 3]
    assert handled == []
    assert producer.sent == []


async def test_the_handled_message_says_where_the_record_came_from_and_which_attempt() -> None:
    consumer = FakeConsumer([])
    handled: list[InboundMessage] = []
    intake = _intake(consumer, handled, fail_times=1)
    assert await intake.process(_record(9))
    trace = handled[0].trace
    assert (trace["kafka.partition"], trace["kafka.offset"], trace["kafka.attempt"]) == (0, 9, 2)
    assert trace["message_id"]


async def test_a_handled_turn_adds_no_intake_span() -> None:
    tracer = RecordingTracer()
    intake = _intake(FakeConsumer([]), [], tracer=tracer)
    assert await intake.process(_record(5))
    assert tracer.opened == []


async def test_retries_and_the_dead_letter_of_one_record_are_spans_in_one_trace() -> None:
    tracer = RecordingTracer()
    producer = FakeProducer()
    intake = _intake(FakeConsumer([]), [], fail_times=99, dead_letter=producer, tracer=tracer)
    await intake.process(_record(4))

    spans = tracer.of(SpanKind.INTAKE)
    assert [span.spec.name for span in spans] == ["kafka:retry", "kafka:retry", "kafka:dead_letter"]
    assert {span.spec.trace_key for span in spans} == {"kafka:turn.inbound:0:4"}
    assert [span.spec.metadata["kafka.attempt"] for span in spans] == [1, 2, 3]
    assert all(span.handle.updates == [{"error": "ConnectionError"}] for span in spans)
    dead = spans[-1].spec
    assert dead.metadata["reason"] == "ConnectionError after 3 attempts"
    assert dead.metadata["dead_letter_published"] is True
    assert dead.metadata["kafka.offset"] == 4
    assert "intake:kafka" in dead.tags
    assert "hello" not in str([span.spec for span in spans]), "never the record's content"
    assert "915550000001" not in str([span.spec for span in spans])


async def test_an_unreadable_record_is_a_dead_letter_span_that_says_if_it_was_published() -> None:
    tracer = RecordingTracer()
    producer = FakeProducer()
    producer.fail = True
    intake = _intake(FakeConsumer([]), [], dead_letter=producer, tracer=tracer)
    await intake.process(_record(1, b"garbage"))

    (span,) = tracer.of(SpanKind.INTAKE)
    assert span.spec.name == "kafka:dead_letter"
    assert span.spec.metadata["reason"] == "body does not match the inbound contract"
    assert span.spec.metadata["dead_letter_published"] is False
    assert span.handle.updates == [{"error": "UNSUPPORTED_RECORD"}]


async def test_an_ignored_event_type_is_traced_once_per_process() -> None:
    tracer = RecordingTracer()
    consumer = FakeConsumer([])
    intake = _intake(consumer, [], tracer=tracer)
    for offset in (1, 2):
        record = BrokerRecord("turn.inbound", 0, offset, "k", b"{}", {"eventType": b"call.ended"})
        assert await intake.process(record)

    (span,) = tracer.of(SpanKind.INTAKE)
    assert span.spec.name == "kafka:ignored"
    assert span.spec.metadata["event_type"] == "call.ended"
    assert span.handle.updates == [], "an ignored record is not an error"
    assert consumer.committed == [1, 2]
