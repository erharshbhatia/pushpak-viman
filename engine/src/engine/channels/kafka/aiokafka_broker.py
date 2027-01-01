"""aiokafka adapter for the broker ports (vendor isolation: the only importer of `aiokafka`).

The producer is idempotent with `acks=all`; the consumer commits manually, after a record is
handled."""

import ssl
from collections import deque
from collections.abc import Mapping
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition

from engine.channels.kafka.broker import BrokerRecord, RecordConsumer, RecordProducer
from engine.settings import KafkaSettings


def _security(settings: KafkaSettings) -> dict[str, Any]:
    options: dict[str, Any] = {"security_protocol": settings.security_protocol}
    if settings.security_protocol in ("SSL", "SASL_SSL"):
        options["ssl_context"] = ssl.create_default_context()
    if settings.sasl_mechanism:
        options["sasl_mechanism"] = settings.sasl_mechanism
        options["sasl_plain_username"] = settings.sasl_username
        if settings.sasl_password is not None:
            options["sasl_plain_password"] = settings.sasl_password.get_secret_value()
    return options


class AiokafkaProducer:
    def __init__(self, settings: KafkaSettings) -> None:
        self._producer = AIOKafkaProducer(
            bootstrap_servers=settings.bootstrap_servers,
            acks="all",
            enable_idempotence=True,
            **_security(settings),
        )
        self._started = False

    async def send(
        self, topic: str, *, key: str, value: bytes, headers: Mapping[str, bytes]
    ) -> None:
        if not self._started:
            await self._producer.start()
            self._started = True
        await self._producer.send_and_wait(
            topic, value=value, key=key.encode(), headers=list(headers.items())
        )

    async def stop(self) -> None:
        if self._started:
            await self._producer.stop()
            self._started = False


class AiokafkaConsumer:
    def __init__(
        self,
        settings: KafkaSettings,
        *,
        topic: str | None = None,
        group_id: str | None = None,
        offset_reset: str = "earliest",
    ) -> None:
        self._buffer: deque[BrokerRecord] = deque()
        self._fetch_max_records = settings.fetch_max_records
        self._consumer = AIOKafkaConsumer(
            topic or settings.inbound_topic,
            bootstrap_servers=settings.bootstrap_servers,
            group_id=settings.group_id if topic is None else group_id,
            enable_auto_commit=False,
            auto_offset_reset=offset_reset,
            **_security(settings),
        )

    async def start(self) -> None:
        await self._consumer.start()

    async def stop(self) -> None:
        await self._consumer.stop()

    async def next_record(self, timeout_s: float) -> BrokerRecord | None:
        buffered = self._next_assigned()
        if buffered is not None:
            return buffered
        batch = await self._consumer.getmany(
            timeout_ms=int(timeout_s * 1000), max_records=self._fetch_max_records
        )
        for records in batch.values():
            for record in records:
                self._buffer.append(
                    BrokerRecord(
                        topic=record.topic,
                        partition=record.partition,
                        offset=record.offset,
                        key=None
                        if record.key is None
                        else bytes(record.key).decode(errors="replace"),
                        value=None if record.value is None else bytes(record.value),
                        headers={name: bytes(value or b"") for name, value in record.headers},
                    )
                )
        return self._next_assigned()

    def _next_assigned(self) -> BrokerRecord | None:
        assigned = self._consumer.assignment()
        while self._buffer:
            record = self._buffer.popleft()
            if TopicPartition(record.topic, record.partition) in assigned:
                return record
        return None

    async def commit(self, record: BrokerRecord) -> None:
        await self._consumer.commit(
            {TopicPartition(record.topic, record.partition): record.offset + 1}
        )


def create_producer(settings: KafkaSettings) -> RecordProducer:
    return AiokafkaProducer(settings)


def create_consumer(
    settings: KafkaSettings,
    *,
    topic: str | None = None,
    group_id: str | None = None,
    offset_reset: str = "earliest",
) -> RecordConsumer:
    """The engine's consumer (inbound topic, the configured group); a `topic` reads another
    topic instead, with `group_id` (None: no group) and `offset_reset` (a dev tool)."""
    return AiokafkaConsumer(settings, topic=topic, group_id=group_id, offset_reset=offset_reset)
