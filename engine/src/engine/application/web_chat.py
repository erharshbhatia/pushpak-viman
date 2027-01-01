"""`WebChat`: the `web` channel's use cases (the web demo).

- `open(user_key, new)`: `StartConversation` on channel `web`, then the conversation's feed.
- `send(user_key, message id, text | button, after)`: `HandleTurn` with the page's unique
  message id (a retried POST is a duplicate), then the feed after `after`.
- `messages(user_key, after)`: marks the channel's due outbox rows delivered and returns the
  feed after `after` — how the page sees background replies (callbacks, timers) that the
  worker wrote.

The user key is the channel's customer identifier (a phone number in the demo; PII, never
logged here).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from engine.application.conversation_feed import Feed, read_feed
from engine.channels.web import WEB_CHANNEL
from engine.conversation.manager import TurnReply
from engine.conversation.opening import ConversationStarted
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.contact import ContactChannel
from engine.domain.conversation import ConversationId
from engine.persistence.ports.uow import UnitOfWorkFactory

type HandleTurnFn = Callable[[InboundMessage], Awaitable[TurnReply]]


class StartConversationFn(Protocol):
    """`engine.conversation.opening.StartConversation` as this use case calls it."""

    async def __call__(
        self, *, channel: str, user_key: str, new: bool = False
    ) -> ConversationStarted: ...


type DeliverPendingFn = Callable[[], Awaitable[int]]


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnSent:
    feed: Feed
    duplicate: bool
    queued: bool
    """Another worker holds the conversation; its replies arrive through `messages`."""


class WebChat:
    def __init__(
        self,
        *,
        handle_turn: HandleTurnFn,
        start_conversation: StartConversationFn,
        deliver_pending: DeliverPendingFn,
        uow_factory: UnitOfWorkFactory,
        tenant_id: str,
        feed_limit: int,
    ) -> None:
        self._handle_turn = handle_turn
        self._start = start_conversation
        self._deliver_pending = deliver_pending
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id
        self._feed_limit = feed_limit

    async def open(self, *, user_key: str, new: bool) -> Feed:
        started = await self._start(channel=WEB_CHANNEL, user_key=user_key, new=new)
        await self._deliver_pending()
        return await self._feed(ConversationId(started.conversation_id), after=None)

    async def send(
        self,
        *,
        user_key: str,
        message_id: str,
        text: str | None,
        button: str | None,
        after: UUID | None,
    ) -> TurnSent:
        reply = await self._handle_turn(
            InboundMessage(
                channel=WEB_CHANNEL,
                user_key=user_key,
                channel_msg_id=message_id,
                text=text,
                button=button,
            )
        )
        await self._deliver_pending()
        feed = await self._feed(ConversationId(reply.conversation_id), after=after)
        return TurnSent(feed=feed, duplicate=reply.duplicate, queued=reply.queued)

    async def messages(self, *, user_key: str, after: UUID | None) -> Feed | None:
        """The feed of the user's open conversation, or None when there is none."""
        conversation_id = await self._open_conversation(user_key)
        if conversation_id is None:
            return None
        await self._deliver_pending()
        return await self._feed(conversation_id, after=after)

    async def _feed(self, conversation_id: ConversationId, *, after: UUID | None) -> Feed:
        return await read_feed(
            self._uow_factory, conversation_id, after=after, limit=self._feed_limit
        )

    async def _open_conversation(self, user_key: str) -> ConversationId | None:
        async with self._uow_factory() as uow:
            contact = await uow.contacts.find(self._tenant_id, ContactChannel.WEB, user_key)
            if contact is None:
                return None
            conversation = await uow.conversations.find_open_for_contact(contact.contact_id)
        return None if conversation is None else conversation.conversation_id
