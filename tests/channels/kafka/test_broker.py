"""The vendor adapter buffers fetched batches but commits only the supplied record."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from engine.channels.kafka import aiokafka_broker
from engine.settings import KafkaSettings


async def test_batch_is_buffered_and_empty_poll_returns_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [
        SimpleNamespace(
            topic="in",
            partition=0,
            offset=n,
            key=b"user",
            value=b"body",
            headers=[("eventType", b"message.inbound")],
        )
        for n in (1, 2)
    ]
    vendor = SimpleNamespace(
        getmany=AsyncMock(side_effect=[{0: records}, {}]),
        commit=AsyncMock(),
        assignment=Mock(return_value={("in", 0)}),
    )
    monkeypatch.setattr(aiokafka_broker, "AIOKafkaConsumer", Mock(return_value=vendor))
    consumer = aiokafka_broker.AiokafkaConsumer(KafkaSettings(fetch_max_records=10))
    first = await consumer.next_record(1)
    second = await consumer.next_record(1)
    assert first is not None
    assert second is not None
    assert (first.offset, second.offset) == (1, 2)
    vendor.getmany.assert_awaited_once_with(timeout_ms=1000, max_records=10)
    await consumer.commit(first)
    vendor.commit.assert_awaited_once_with({("in", 0): 2})
    assert await consumer.next_record(1) is None


async def test_rebalance_discards_buffered_records_from_revoked_partitions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records = [
        SimpleNamespace(
            topic="in", partition=partition, offset=offset, key=None, value=b"body", headers=[]
        )
        for partition, offset in ((0, 1), (0, 2), (1, 3))
    ]
    vendor = SimpleNamespace(
        getmany=AsyncMock(side_effect=[{0: records}, {}]),
        assignment=Mock(return_value={("in", 0), ("in", 1)}),
    )
    monkeypatch.setattr(aiokafka_broker, "AIOKafkaConsumer", Mock(return_value=vendor))
    consumer = aiokafka_broker.AiokafkaConsumer(KafkaSettings())
    first = await consumer.next_record(1)
    assert first is not None
    assert first.offset == 1
    vendor.assignment.return_value = {("in", 1)}
    remaining = await consumer.next_record(1)
    assert remaining is not None
    assert (remaining.partition, remaining.offset) == (1, 3)
    vendor.getmany.assert_awaited_once()
    assert await consumer.next_record(1) is None


async def test_unassigned_fetched_records_are_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    record = SimpleNamespace(topic="in", partition=0, offset=1, key=None, value=b"body", headers=[])
    vendor = SimpleNamespace(
        getmany=AsyncMock(return_value={0: [record]}), assignment=Mock(return_value=set())
    )
    monkeypatch.setattr(aiokafka_broker, "AIOKafkaConsumer", Mock(return_value=vendor))
    consumer = aiokafka_broker.AiokafkaConsumer(KafkaSettings())
    assert await consumer.next_record(1) is None
