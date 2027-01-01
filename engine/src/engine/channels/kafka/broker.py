"""The broker seen by the Kafka channel: two small ports, so intake and delivery run (and are
tested) without a broker. `aiokafka_broker` is the real implementation."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class BrokerRecord:
    topic: str
    partition: int
    offset: int
    key: str | None
    value: bytes | None
    headers: Mapping[str, bytes]


class RecordConsumer(Protocol):
    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    async def next_record(self, timeout_s: float) -> BrokerRecord | None:
        """The next record of the consumer's partitions, or None after `timeout_s`."""
        ...

    async def commit(self, record: BrokerRecord) -> None:
        """Mark `record` (and everything before it on its partition) as handled."""
        ...


class RecordProducer(Protocol):
    async def send(
        self, topic: str, *, key: str, value: bytes, headers: Mapping[str, bytes]
    ) -> None:
        """Publish and wait for the broker's acknowledgement; raises when it fails."""
        ...

    async def stop(self) -> None: ...
