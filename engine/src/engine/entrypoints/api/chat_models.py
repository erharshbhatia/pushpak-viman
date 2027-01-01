"""The `/v1/chat` feed models (`ChatFeed`, `ChatMessage`, `MessageMeta`, `TurnResponse`) and
their conversion from the application's `Feed`, shared by the `web` chat router and the
builder's preview router, so the builder UI renders both with the same code.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from engine.application.conversation_feed import Feed, FeedEntry
from engine.domain.conversation import TurnDirection
from engine.response.composer_types import Choice, LinkCard


class MessageMeta(BaseModel):
    source: Literal["turn", "system"]
    """`turn`: a reply to an inbound turn; `system`: opening or background reply."""
    layer: str | None = None
    act: str | None = None
    policy_rule: str | None = None
    shortcut: str | None = None
    target_graph: str | None = None
    traversal_id: UUID | None = None
    target_ref: str | None = None
    """The root graph version the reply's traversal pinned (`id@version`), when known."""


class ChatMessage(BaseModel):
    id: UUID
    direction: Literal["in", "out"]
    at: datetime
    text: str | None
    button: str | None = None
    message_id: str | None = None
    choices: list[Choice] = Field(default_factory=list)
    list_label: str | None = None
    link: LinkCard | None = None
    meta: MessageMeta | None = None


class ChatFeed(BaseModel):
    conversation_id: UUID
    cursor: UUID | None
    messages: list[ChatMessage]


class TurnResponse(ChatFeed):
    duplicate: bool
    queued: bool


def chat_feed(feed: Feed) -> ChatFeed:
    return ChatFeed(
        conversation_id=feed.conversation_id,
        cursor=feed.cursor,
        messages=[chat_message(entry) for entry in feed.entries],
    )


def chat_message(entry: FeedEntry) -> ChatMessage:
    if entry.direction is TurnDirection.IN or entry.message is None:
        return ChatMessage(
            id=entry.turn_id,
            direction="in",
            at=entry.at,
            text=entry.text,
            button=entry.button,
            message_id=entry.channel_msg_id,
        )
    message = entry.message
    binding = entry.binding
    meta = (
        MessageMeta(
            source="system", traversal_id=entry.traversal_id, target_ref=entry.traversal_ref
        )
        if binding is None
        else MessageMeta(
            source="turn",
            layer=binding.source,
            act=binding.act or None,
            policy_rule=binding.rule,
            shortcut=binding.form,
            target_graph=binding.target_graph,
            traversal_id=entry.traversal_id,
            target_ref=entry.traversal_ref,
        )
    )
    return ChatMessage(
        id=entry.turn_id,
        direction="out",
        at=entry.at,
        text=message.text,
        choices=list(message.choices),
        list_label=message.list_label,
        link=message.link,
        meta=meta,
    )
