"""`/v1/chat/conversations`, `/v1/chat/saved` and `/v1/chat/shared`: reading chats back.

- `GET /v1/chat/conversations?q=&status=&language=&graph_id=&channel=&since=&until=&cursor=&limit=`
  → stored chats, latest activity first, with `total` and `next_cursor`.
- `GET /v1/chat/conversations/{id}` → one chat: its summary, workflows and whole transcript,
  each reply with how it was decided (`meta`, as in the live feed).
- `GET|POST /v1/chat/saved` → saved chats; save one (`{conversation_id, name?}`). Saving a chat
  again moves it on to the latest message and keeps its link.
- `GET|PATCH|DELETE /v1/chat/saved/{id}` → read, rename or delete one (deleting ends the link).
- `GET /v1/chat/shared/{token}` → what a link shows: the words only, identifiers hidden.

They have the chat API's rule: this machine only, and no page of another site. A share link
therefore opens on this machine only.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

from engine.application.chat_history import (
    NAME_LIMIT,
    ChatHistory,
    ChatTranscript,
    SharedChat,
)
from engine.domain.conversation import ConversationOwner, ConversationStatus
from engine.domain.conversation_history import (
    ChatStatus,
    ConversationFilter,
    ConversationRun,
    ConversationSummary,
    SavedChat,
)
from engine.domain.traversal import TraversalStatus
from engine.entrypoints.api.chat_models import ChatMessage, chat_message
from engine.entrypoints.api.local_only import LocalOnlyPolicy
from engine.entrypoints.api.problems import guarded_route
from engine.persistence.ports.results import Cursor

type ChatName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_LIMIT)
]


class SaveRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    conversation_id: UUID
    name: ChatName | None = None


class RenameRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: ChatName


class WorkflowRun(BaseModel):
    """One workflow started in the chat."""

    traversal_id: UUID
    graph_id: str
    graph_version: int
    status: TraversalStatus
    outcome: str | None
    started_at: datetime


class ConversationRow(BaseModel):
    conversation_id: UUID
    channel: str
    contact: str
    """Who the chat is with, masked: the last four characters of the channel's key."""
    status: ChatStatus
    language: str | None
    started_at: datetime
    last_activity_at: datetime
    closed_at: datetime | None
    messages: int
    last_customer_text: str | None
    workflows: list[WorkflowRun]


class ConversationPage(BaseModel):
    items: list[ConversationRow]
    total: int
    next_cursor: str | None


class SavedChatRow(BaseModel):
    id: UUID
    conversation_id: UUID
    name: str
    share_token: str
    messages: int
    created_at: datetime
    updated_at: datetime


class SavedChats(BaseModel):
    items: list[SavedChatRow]


class ConversationTranscript(BaseModel):
    conversation: ConversationRow
    messages: list[ChatMessage]
    truncated: bool
    """Older messages exist than are shown."""
    saved: SavedChatRow | None


class SharedChatMessage(BaseModel):
    direction: Literal["in", "out"]
    at: datetime
    text: str
    choices: list[str]


class SharedChatView(BaseModel):
    name: str
    saved_at: datetime
    messages: list[SharedChatMessage]
    truncated: bool


def create_chat_history_router(history: ChatHistory, policy: LocalOnlyPolicy) -> APIRouter:
    router = APIRouter(prefix="/v1/chat", tags=["chat"], route_class=guarded_route(policy))

    @router.get("/conversations")
    async def list_conversations(
        q: Annotated[str | None, Query(max_length=200)] = None,
        status: ChatStatus | None = None,
        language: Annotated[str | None, Query(max_length=20)] = None,
        graph_id: Annotated[str | None, Query(max_length=100)] = None,
        channel: Annotated[str | None, Query(max_length=40)] = None,
        since: AwareDatetime | None = None,
        until: AwareDatetime | None = None,
        cursor: Annotated[str | None, Query(max_length=200)] = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ) -> ConversationPage:
        where = ConversationFilter(
            text=(q or "").strip() or None,
            status=status,
            language=language,
            graph_id=graph_id,
            channel=channel,
            since=since,
            until=until,
        )
        try:
            found = await history.search(
                where, limit=limit, after=None if cursor is None else Cursor(cursor)
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail="the cursor is not valid") from error
        following = found.page.next_cursor
        return ConversationPage(
            items=[_row(summary) for summary in found.page.items],
            total=found.total,
            next_cursor=None if following is None else following.token,
        )

    @router.get("/conversations/{conversation_id}")
    async def read_conversation(conversation_id: UUID) -> ConversationTranscript:
        return _transcript(await history.read(conversation_id), "conversation")

    @router.get("/saved")
    async def list_saved() -> SavedChats:
        return SavedChats(items=[_saved(chat) for chat in await history.list_saved()])

    @router.post("/saved")
    async def save_chat(body: SaveRequest) -> SavedChatRow:
        saved = await history.save(body.conversation_id, name=body.name)
        if saved is None:
            raise HTTPException(status_code=404, detail="no such conversation, or it is empty")
        return _saved(saved)

    @router.get("/saved/{saved_chat_id}")
    async def read_saved(saved_chat_id: UUID) -> ConversationTranscript:
        return _transcript(await history.read_saved(saved_chat_id), "saved chat")

    @router.patch("/saved/{saved_chat_id}")
    async def rename_saved(saved_chat_id: UUID, body: RenameRequest) -> SavedChatRow:
        saved = await history.rename(saved_chat_id, name=body.name)
        if saved is None:
            raise HTTPException(status_code=404, detail="no such saved chat")
        return _saved(saved)

    @router.delete("/saved/{saved_chat_id}", status_code=204)
    async def delete_saved(saved_chat_id: UUID) -> Response:
        if not await history.delete(saved_chat_id):
            raise HTTPException(status_code=404, detail="no such saved chat")
        return Response(status_code=204)

    @router.get("/shared/{token}")
    async def read_shared(token: str) -> SharedChatView:
        shared = await history.shared(token)
        if shared is None:
            raise HTTPException(status_code=404, detail="this link is not active")
        return _shared(shared)

    return router


def _transcript(chat: ChatTranscript | None, what: str) -> ConversationTranscript:
    if chat is None:
        raise HTTPException(status_code=404, detail=f"no such {what}")
    return ConversationTranscript(
        conversation=_row(chat.summary),
        messages=[chat_message(entry) for entry in chat.entries],
        truncated=chat.truncated,
        saved=None if chat.saved is None else _saved(chat.saved),
    )


def _row(summary: ConversationSummary) -> ConversationRow:
    chat = summary.conversation
    status = ChatStatus.OPEN
    if chat.status is ConversationStatus.CLOSED:
        status = ChatStatus.CLOSED
    elif chat.owner is ConversationOwner.AGENT:
        status = ChatStatus.WITH_PERSON
    return ConversationRow(
        conversation_id=chat.conversation_id,
        channel=chat.channel,
        contact=f"••••{summary.user_key[-4:]}" if len(summary.user_key) > 4 else "••••",
        status=status,
        language=summary.language,
        started_at=chat.started_at,
        last_activity_at=chat.last_turn_at,
        closed_at=chat.closed_at,
        messages=summary.messages,
        last_customer_text=summary.last_customer_text,
        workflows=[_run(run) for run in summary.runs],
    )


def _run(run: ConversationRun) -> WorkflowRun:
    return WorkflowRun(
        traversal_id=run.traversal_id,
        graph_id=run.graph_id,
        graph_version=run.graph_version,
        status=run.status,
        outcome=run.outcome,
        started_at=run.started_at,
    )


def _saved(chat: SavedChat) -> SavedChatRow:
    return SavedChatRow(
        id=chat.saved_chat_id,
        conversation_id=chat.conversation_id,
        name=chat.name,
        share_token=chat.share_token,
        messages=chat.messages,
        created_at=chat.created_at,
        updated_at=chat.updated_at,
    )


def _shared(shared: SharedChat) -> SharedChatView:
    return SharedChatView(
        name=shared.saved.name,
        saved_at=shared.saved.updated_at,
        messages=[
            SharedChatMessage(
                direction="in" if message.from_customer else "out",
                at=message.at,
                text=message.text,
                choices=list(message.choices),
            )
            for message in shared.messages
        ],
        truncated=shared.truncated,
    )
