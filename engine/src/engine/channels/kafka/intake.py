"""Kafka intake: one record at a time, offset committed after the turn is handled.

A record that cannot be read, that the engine does not handle, or whose handling fails for a
deterministic reason (validation, mapping) is dead-lettered at once. A transient failure
(database, connection) is retried with a growing pause up to `max_attempts`, then dead-lettered.
Dead-lettering is a log line (never content) plus, when a topic is configured, the original
record published there with a `deadLetterReason` header; either way the offset is committed, so a
bad record never blocks its partition. A redelivery of a handled turn is a duplicate the gateway
recognises.

A handled turn is traced by its own turn span. A failed attempt and a dead-lettered record each
leave one small root span, with where the record came from and never its content; all spans of
one record share a trace. An ignored event type leaves one span the first time this process
sees it (the types are expected and frequent)."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace

from pydantic import ValidationError

from engine.channels.kafka.broker import BrokerRecord, RecordConsumer, RecordProducer
from engine.channels.kafka.contract import Ignored, MappingError, Unsupported, parse_inbound
from engine.conversation.turn_gateway import ChannelSessionMismatch, InboundMessage
from engine.observability.logging import get_logger
from engine.observability.tracing import Attribute, NoOpTracer, SpanKind, SpanSpec, Tracer

log = get_logger(__name__)

type HandleMessage = Callable[[InboundMessage], Awaitable[object]]
type AfterTurn = Callable[[], Awaitable[None]]

DEAD_LETTER_REASON = "deadLetterReason"
_DETERMINISTIC = (ValidationError, MappingError, ChannelSessionMismatch)


class KafkaIntake:
    def __init__(
        self,
        *,
        consumer: RecordConsumer,
        handle: HandleMessage,
        channel_map: Mapping[str, str],
        poll_timeout_s: float = 1.0,
        backoff_max_s: float = 30.0,
        max_attempts: int = 5,
        dead_letter: RecordProducer | None = None,
        dead_letter_topic: str | None = None,
        after_turn: AfterTurn | None = None,
        tracer: Tracer | None = None,
    ) -> None:
        self._tracer: Tracer = tracer if tracer is not None else NoOpTracer()
        self._ignored_traced: set[str] = set()
        self._consumer = consumer
        self._handle = handle
        self._channel_map = channel_map
        self._poll_timeout_s = poll_timeout_s
        self._backoff_max_s = backoff_max_s
        self._max_attempts = max_attempts
        self._dead_letter = dead_letter
        self._dead_letter_topic = dead_letter_topic
        self._after_turn = after_turn

    async def run(self, stop: asyncio.Event) -> None:
        await self._consumer.start()
        try:
            while not stop.is_set():
                record = await self._consumer.next_record(self._poll_timeout_s)
                if record is not None:
                    await self.process(record, stop)
        finally:
            await self._consumer.stop()

    async def process(self, record: BrokerRecord, stop: asyncio.Event | None = None) -> bool:
        """Handle one record; False if stopped while retrying or the commit failed."""
        parsed = parse_inbound(record.value, record.headers, self._channel_map)
        if isinstance(parsed, Unsupported):
            return await self._give_up(record, parsed.reason, category="UNSUPPORTED_RECORD")
        if isinstance(parsed, Ignored):
            if parsed.event_type not in self._ignored_traced:
                # Expected and frequent (several per call): one span per type says the engine
                # sees and skips it; every record is still logged above.
                self._ignored_traced.add(parsed.event_type)
                self._trace(
                    record, "ignored", {"event_type": parsed.event_type, "first_seen": True}
                )
            log.info(
                "kafka.record_ignored",
                event_type=parsed.event_type,
                partition=record.partition,
                offset=record.offset,
            )
            return await self._commit(record)
        pause = 1.0
        attempt = 1
        while True:
            try:
                # Where the record came from, for the turn's trace (never its content).
                where = {
                    "kafka.partition": record.partition,
                    "kafka.offset": record.offset,
                    "kafka.attempt": attempt,
                }
                await self._handle(replace(parsed, trace={**parsed.trace, **where}))
                break
            except _DETERMINISTIC as error:
                return await self._give_up(
                    record,
                    f"{type(error).__name__} while handling",
                    category=type(error).__name__,
                    details={**parsed.trace, "kafka.attempt": attempt},
                )
            except Exception as error:  # transient (database, connection): retry, then give up
                log.error(
                    "kafka.turn_failed",
                    error=type(error).__name__,
                    partition=record.partition,
                    offset=record.offset,
                    attempt=attempt,
                )
                if attempt >= self._max_attempts:
                    return await self._give_up(
                        record,
                        f"{type(error).__name__} after {attempt} attempts",
                        category=type(error).__name__,
                        details={**parsed.trace, "kafka.attempt": attempt},
                    )
                if stop is not None and stop.is_set():
                    return False
                self._trace(
                    record,
                    "retry",
                    {**parsed.trace, "kafka.attempt": attempt, "retry_in_s": pause},
                    error=type(error).__name__,
                )
                await asyncio.sleep(pause)
                pause = min(pause * 2, self._backoff_max_s)
                attempt += 1
        committed = await self._commit(record)
        if self._after_turn is not None:
            await self._after_turn()
        return committed

    async def _commit(self, record: BrokerRecord) -> bool:
        try:
            await self._consumer.commit(record)
        except Exception as error:
            log.error(
                "kafka.commit_failed",
                error=type(error).__name__,
                partition=record.partition,
                offset=record.offset,
            )
            return False
        return True

    def _trace(
        self,
        record: BrokerRecord,
        what: str,
        details: Mapping[str, Attribute],
        *,
        error: str | None = None,
    ) -> None:
        """One root span for a record that did not end as a handled turn. Only reached off the
        normal path; `details` and `error` are safe to log (never content)."""
        spec = SpanSpec(
            kind=SpanKind.INTAKE,
            name=f"kafka:{what}",
            trace_key=f"kafka:{record.topic}:{record.partition}:{record.offset}",
            tags=("intake:kafka", f"kafka:{what}"),
            metadata={
                **details,
                "result": what,
                "kafka.topic": record.topic,
                "kafka.partition": record.partition,
                "kafka.offset": record.offset,
            },
        )
        with self._tracer.span(spec) as span:
            if error is not None:
                span.update(error=error)

    async def _give_up(
        self,
        record: BrokerRecord,
        reason: str,
        *,
        category: str,
        details: Mapping[str, Attribute] | None = None,
    ) -> bool:
        """Log (no content), dead-letter if configured, and commit so the partition moves on."""
        log.warning(
            "kafka.record_dead_lettered",
            reason=reason,
            partition=record.partition,
            offset=record.offset,
            topic_configured=self._dead_letter_topic is not None,
        )
        if self._dead_letter is not None and self._dead_letter_topic is not None:
            try:
                await self._dead_letter.send(
                    self._dead_letter_topic,
                    key=record.key or "",
                    value=record.value or b"",
                    headers={**record.headers, DEAD_LETTER_REASON: reason.encode()},
                )
            except Exception as error:  # the record is still skipped: never block the partition
                log.error("kafka.dead_letter_failed", error=type(error).__name__)
                published = False
            else:
                published = True
        else:
            published = False
        self._trace(
            record,
            "dead_letter",
            {**(details or {}), "reason": reason, "dead_letter_published": published},
            error=category,
        )
        return await self._commit(record)
