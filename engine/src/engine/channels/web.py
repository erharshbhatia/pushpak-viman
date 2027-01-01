"""The `web` channel (the web demo): replies are read by the page, not pushed.

Every reply is already an outbound `turn` (`engine.response.outbox.ReplyWriter`); the page
reads them through `GET /v1/chat/messages` (`engine.application.web_chat`). The outbox loop
still runs for this channel so rows do not stay `PENDING`: delivering a row means "it is in
the conversation's feed", which is true once the turn is committed.
"""

from uuid import UUID

from engine.channels.port import Delivered, DeliveryResult
from engine.response.composer_types import OutboundMessage

WEB_CHANNEL = "web"


class WebFeedDelivery:
    """`ChannelDelivery` for `web`: marks rows delivered; the feed read serves the content."""

    @property
    def name(self) -> str:
        return WEB_CHANNEL

    async def deliver(self, conversation_id: UUID, message: OutboundMessage) -> DeliveryResult:
        return Delivered()
