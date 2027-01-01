"""`/v1/chat/*`: the `web` channel's HTTP API (the web demo; the page in `playground/web/`).

- `POST /v1/chat/sessions {user_key, new}` → the conversation's feed (opening reply included).
- `POST /v1/chat/turns {user_key, message_id, text | button, after}` → the feed after `after`
  (the customer's turn and the replies). `message_id` is the page's unique id for the message;
  a retried POST with the same id returns the stored reply (`duplicate: true`).
- `GET /v1/chat/messages?user_key=&after=` → the feed after `after` (background replies);
  404 when the user has no open conversation.

Each message: `id` (turn id, the cursor), `direction` (`in`/`out`), `text`, `choices`
(label + opaque payload to send back as `button`), `link` card, and `meta` (how the turn was
bound: layer, act, rule, target graph, traversal id) for the demo's trace panel.
"""

from typing import Self
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from engine.application.web_chat import WebChat
from engine.entrypoints.api.chat_models import ChatFeed, TurnResponse, chat_feed
from engine.entrypoints.api.local_only import LocalOnlyPolicy
from engine.entrypoints.api.problems import guarded_route

_USER_KEY = Field(min_length=1, max_length=254)


class _Request(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class SessionRequest(_Request):
    user_key: str = _USER_KEY
    new: bool = False


class TurnRequest(_Request):
    user_key: str = _USER_KEY
    message_id: str = Field(min_length=1, max_length=128)
    text: str | None = Field(default=None, min_length=1, max_length=4000)
    button: str | None = Field(default=None, min_length=1, max_length=200)
    after: UUID | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.text is None) == (self.button is None):
            raise ValueError("send exactly one of `text` or `button`")
        return self


CHAT_POLICY = LocalOnlyPolicy.of(api="chat", needs_client_header=False, guards_reads=True)
"""This machine only, and no page of another site."""


def create_chat_router(chat: WebChat, policy: LocalOnlyPolicy = CHAT_POLICY) -> APIRouter:
    """`user_key` is whatever the page says, so the API is for this machine only (`policy`): a
    deployment reaches customers through a channel that verifies them."""
    router = APIRouter(prefix="/v1/chat", tags=["chat"], route_class=guarded_route(policy))

    @router.post("/sessions")
    async def open_session(body: SessionRequest) -> ChatFeed:
        return chat_feed(await chat.open(user_key=body.user_key, new=body.new))

    @router.post("/turns")
    async def send_turn(body: TurnRequest) -> TurnResponse:
        sent = await chat.send(
            user_key=body.user_key,
            message_id=body.message_id,
            text=body.text,
            button=body.button,
            after=body.after,
        )
        feed = chat_feed(sent.feed)
        return TurnResponse(**feed.model_dump(), duplicate=sent.duplicate, queued=sent.queued)

    @router.get("/messages")
    async def read_messages(user_key: str, after: UUID | None = None) -> ChatFeed:
        feed = await chat.messages(user_key=user_key, after=after)
        if feed is None:
            raise HTTPException(status_code=404, detail="no open conversation for this user")
        return chat_feed(feed)

    return router
