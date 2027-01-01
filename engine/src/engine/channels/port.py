"""The channel port: how an `OutboundMessage` becomes something one channel can show.

`ChannelAdapter` renders; `ChannelDelivery` sends a rendered reply (driven by the outbox
loop, `engine.response.outbox`). Channels are registered at bootstrap; nothing branches on a
channel name.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from engine.channels.rendering import ChannelLimits, ChoiceLayout
from engine.domain.errors import EngineError
from engine.response.composer_types import OutboundMessage


@dataclass(frozen=True, slots=True, kw_only=True)
class ChannelRendering:
    """A message rendered for one channel: the text shown and the choice layout behind it
    (so the channel can map what the customer taps or types back to a payload)."""

    channel: str
    text: str
    layout: ChoiceLayout


class ChannelAdapter(Protocol):
    @property
    def name(self) -> str:
        """The channel name templates select by (`cli`, `webchat`, `whatsapp`)."""
        ...

    @property
    def limits(self) -> ChannelLimits: ...

    def render(self, message: OutboundMessage, *, page: int = 0) -> ChannelRendering:
        """Render within the channel's limits; `page` selects a page of a long list."""
        ...


class UnknownChannel(EngineError):
    """No channel adapter is registered under the requested name."""


class ChannelRegistry:
    def __init__(self, adapters: Iterable[ChannelAdapter] = ()) -> None:
        self._adapters: dict[str, ChannelAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: ChannelAdapter) -> None:
        if adapter.name in self._adapters:
            raise ValueError(f"channel '{adapter.name}' is already registered")
        self._adapters[adapter.name] = adapter

    def get(self, name: str) -> ChannelAdapter:
        try:
            return self._adapters[name]
        except KeyError:
            raise UnknownChannel(f"no channel adapter named '{name}'") from None

    def names(self) -> frozenset[str]:
        return frozenset(self._adapters)


@dataclass(frozen=True, slots=True)
class Delivered:
    provider_msg_id: str | None = None


@dataclass(frozen=True, slots=True)
class DeliveryFailed:
    """The channel could not deliver; `retryable` failures are retried by the outbox loop."""

    error: str
    retryable: bool = True


type DeliveryResult = Delivered | DeliveryFailed


class ChannelDelivery(Protocol):
    """Sends replies of one channel. Must be safe to call again for the same outbox row
    after a crash (the outbox dedupe key identifies the reply)."""

    @property
    def name(self) -> str: ...

    async def deliver(self, conversation_id: UUID, message: OutboundMessage) -> DeliveryResult: ...


class ContactPhonePublisher(Protocol):
    """Tells the platform behind a channel the customer's mobile number
    (`engine.contact.set_phone`). Does nothing for a conversation of a channel that has no
    such session; must be safe to call again (the platform ignores a repeat)."""

    async def publish(self, conversation_id: UUID, mobile: str) -> DeliveryResult: ...


class NoContactPhonePublisher:
    async def publish(self, conversation_id: UUID, mobile: str) -> DeliveryResult:
        return Delivered()
