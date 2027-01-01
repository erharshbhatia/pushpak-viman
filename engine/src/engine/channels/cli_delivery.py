"""CLI channel delivery (`rengine chat`): replies are rendered and handed to a sink
(the chat loop prints them and remembers the layout, so a typed number maps back to a
choice's payload)."""

from collections.abc import Awaitable, Callable
from uuid import UUID

from engine.channels.cli import CLI_CHANNEL, CliChannel
from engine.channels.port import ChannelRendering, Delivered, DeliveryResult
from engine.response.composer_types import OutboundMessage

type CliSink = Callable[[UUID, OutboundMessage, ChannelRendering], Awaitable[None]]


class CliDelivery:
    def __init__(self, sink: CliSink, channel: CliChannel | None = None) -> None:
        self._sink = sink
        self._channel = channel or CliChannel()

    @property
    def name(self) -> str:
        return CLI_CHANNEL

    async def deliver(self, conversation_id: UUID, message: OutboundMessage) -> DeliveryResult:
        await self._sink(conversation_id, message, self._channel.render(message))
        return Delivered()
