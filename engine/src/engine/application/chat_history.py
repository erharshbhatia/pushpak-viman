"""`ChatHistory`: reading stored chats back, and saving one under a name with a view-only link.

- `search` / `read`: every chat the engine holds, and one chat's whole transcript.
- `save`: names a chat and gives it a link. Saving again moves the link's end to the latest
  message and keeps the link. Deleting it ends the link; the chat itself stays.
- `shared`: what a link shows: the words, with phone numbers, email addresses and long numbers
  hidden, and nothing about how replies were decided.
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from engine.application.conversation_feed import FeedEntry, read_transcript
from engine.domain.clock import Clock
from engine.domain.conversation import ConversationId, TurnDirection
from engine.domain.conversation_history import (
    ConversationFilter,
    ConversationSummary,
    SavedChat,
)
from engine.domain.ids import IdGenerator
from engine.domain.turn import TurnId
from engine.observability.masking import mask_text
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

TRANSCRIPT_LIMIT = 1000
"""Most turns one read returns: the latest ones."""
SAVED_LIMIT = 500
NAME_LIMIT = 120


def share_token() -> str:
    return secrets.token_urlsafe(24)


@dataclass(frozen=True, slots=True, kw_only=True)
class FoundChats:
    page: Page[ConversationSummary]
    total: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ChatTranscript:
    summary: ConversationSummary
    entries: tuple[FeedEntry, ...]
    truncated: bool
    """Older messages exist than `entries` holds."""
    saved: SavedChat | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SharedMessage:
    from_customer: bool
    at: datetime
    text: str
    choices: tuple[str, ...] = ()
    """The options offered, as they were labelled."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SharedChat:
    saved: SavedChat
    messages: tuple[SharedMessage, ...]
    truncated: bool


class ChatHistory:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
        new_token: Callable[[], str] = share_token,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id
        self._new_token = new_token

    async def search(
        self, where: ConversationFilter, *, limit: int, after: Cursor | None
    ) -> FoundChats:
        """Raises `ValueError` for a cursor that is not one of ours."""
        async with self._uow_factory() as uow:
            history = uow.conversation_history
            return FoundChats(
                page=await history.search(self._tenant_id, where, limit=limit, after=after),
                total=await history.count(self._tenant_id, where),
            )

    async def read(self, conversation_id: UUID) -> ChatTranscript | None:
        async with self._uow_factory() as uow:
            return await self._transcript(uow, ConversationId(conversation_id))

    async def save(self, conversation_id: UUID, *, name: str | None) -> SavedChat | None:
        """Save the chat as it is now. Without a name it keeps the one it has, or is called by
        what the customer last said. None: no such chat, or nothing was said in it yet."""
        now = self._clock.now()
        async with self._uow_factory() as uow:
            chat = await self._transcript(uow, ConversationId(conversation_id))
            if chat is None or not chat.entries:
                return None
            last = chat.entries[-1]
            known = chat.saved.name if chat.saved is not None else None
            saved = await uow.saved_chats.save(
                SavedChat(
                    saved_chat_id=self._ids.new(),
                    tenant_id=self._tenant_id,
                    conversation_id=ConversationId(conversation_id),
                    name=name or known or _name_for(chat.summary),
                    share_token=self._new_token(),
                    through_at=last.at,
                    through_turn_id=TurnId(last.turn_id),
                    messages=chat.summary.messages,
                    created_at=now,
                    updated_at=now,
                )
            )
            await uow.commit()
        return saved

    async def list_saved(self) -> list[SavedChat]:
        async with self._uow_factory() as uow:
            return await uow.saved_chats.list_for(self._tenant_id, limit=SAVED_LIMIT)

    async def read_saved(self, saved_chat_id: UUID) -> ChatTranscript | None:
        """The saved chat up to its mark, with how each reply was decided."""
        async with self._uow_factory() as uow:
            saved = await uow.saved_chats.get(self._tenant_id, saved_chat_id)
            return None if saved is None else await self._transcript(uow, saved=saved)

    async def rename(self, saved_chat_id: UUID, *, name: str) -> SavedChat | None:
        async with self._uow_factory() as uow:
            saved = await uow.saved_chats.rename(
                self._tenant_id, saved_chat_id, name=name, now=self._clock.now()
            )
            await uow.commit()
        return saved

    async def delete(self, saved_chat_id: UUID) -> bool:
        async with self._uow_factory() as uow:
            deleted = await uow.saved_chats.delete(self._tenant_id, saved_chat_id)
            await uow.commit()
        return deleted

    async def shared(self, token: str) -> SharedChat | None:
        async with self._uow_factory() as uow:
            saved = await uow.saved_chats.find_by_token(self._tenant_id, token)
            chat = None if saved is None else await self._transcript(uow, saved=saved)
        if saved is None or chat is None:
            return None
        return SharedChat(
            saved=saved,
            messages=tuple(_public(entry) for entry in chat.entries),
            truncated=chat.truncated,
        )

    async def _transcript(
        self,
        uow: UnitOfWork,
        conversation_id: ConversationId | None = None,
        *,
        saved: SavedChat | None = None,
    ) -> ChatTranscript | None:
        """A chat as it is now, or as far as `saved` goes."""
        through = None if saved is None else (saved.through_at, saved.through_turn_id)
        wanted = conversation_id if saved is None else saved.conversation_id
        if wanted is None:
            return None
        summary = await uow.conversation_history.get(self._tenant_id, wanted)
        if summary is None:
            return None
        entries = await read_transcript(uow, wanted, through=through, limit=TRANSCRIPT_LIMIT)
        total = summary.messages if saved is None else saved.messages
        if saved is None:
            saved = await uow.saved_chats.find_for_conversation(self._tenant_id, wanted)
        return ChatTranscript(
            summary=summary,
            entries=tuple(entries),
            truncated=total > TRANSCRIPT_LIMIT,
            saved=saved,
        )


def _name_for(summary: ConversationSummary) -> str:
    said = " ".join(mask_text(summary.last_customer_text or "").split())
    return said[:60] or f"Chat of {summary.conversation.started_at:%d %b %Y}"


def _public(entry: FeedEntry) -> SharedMessage:
    """What was said, without identifiers, button payloads or how it was decided."""
    message = entry.message
    text = entry.text if message is None else message.text
    return SharedMessage(
        from_customer=entry.direction is TurnDirection.IN,
        at=entry.at,
        text=mask_text(text or ""),
        choices=()
        if message is None
        else tuple(mask_text(choice.label) for choice in message.choices),
    )
