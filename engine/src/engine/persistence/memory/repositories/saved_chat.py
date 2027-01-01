"""Memory twin of `PostgresSavedChatRepository`."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.conversation import ConversationId
from engine.domain.conversation_history import SavedChat
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection

SAVED_CHATS: Collection[tuple[str, ConversationId], SavedChat] = Collection("engine.saved_chat")


class MemorySavedChatRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def save(self, chat: SavedChat) -> SavedChat:
        transaction = self._transaction()
        key = (chat.tenant_id, chat.conversation_id)
        lock_or_conflict(transaction, SAVED_CHATS, key)
        rows = transaction.rows(SAVED_CHATS)
        stored = rows.get(key)
        if stored is not None:
            chat = replace(
                chat,
                saved_chat_id=stored.saved_chat_id,
                share_token=stored.share_token,
                created_at=stored.created_at,
            )
        rows[key] = chat
        return chat

    async def get(self, tenant_id: str, saved_chat_id: UUID) -> SavedChat | None:
        return self._first(tenant_id, lambda chat: chat.saved_chat_id == saved_chat_id)

    async def find_for_conversation(
        self, tenant_id: str, conversation_id: ConversationId
    ) -> SavedChat | None:
        return self._first(tenant_id, lambda chat: chat.conversation_id == conversation_id)

    async def find_by_token(self, tenant_id: str, share_token: str) -> SavedChat | None:
        return self._first(tenant_id, lambda chat: chat.share_token == share_token)

    async def list_for(self, tenant_id: str, *, limit: int) -> list[SavedChat]:
        rows = self._transaction().latest_rows(SAVED_CHATS).values()
        own = [chat for chat in rows if chat.tenant_id == tenant_id]
        own.sort(key=lambda chat: (chat.updated_at, chat.saved_chat_id), reverse=True)
        return own[:limit]

    async def rename(
        self, tenant_id: str, saved_chat_id: UUID, *, name: str, now: datetime
    ) -> SavedChat | None:
        stored = await self.get(tenant_id, saved_chat_id)
        if stored is None:
            return None
        key = (tenant_id, stored.conversation_id)
        transaction = self._transaction()
        lock_or_conflict(transaction, SAVED_CHATS, key)
        renamed = replace(stored, name=name, updated_at=now)
        transaction.rows(SAVED_CHATS)[key] = renamed
        return renamed

    async def delete(self, tenant_id: str, saved_chat_id: UUID) -> bool:
        stored = await self.get(tenant_id, saved_chat_id)
        if stored is None:
            return False
        key = (tenant_id, stored.conversation_id)
        transaction = self._transaction()
        lock_or_conflict(transaction, SAVED_CHATS, key)
        return transaction.rows(SAVED_CHATS).pop(key, None) is not None

    def _first(self, tenant_id: str, matches: Callable[[SavedChat], bool]) -> SavedChat | None:
        rows = self._transaction().latest_rows(SAVED_CHATS).values()
        return next((c for c in rows if c.tenant_id == tenant_id and matches(c)), None)
