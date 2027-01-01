"""`SavedChatRepository` (`saved_chat`): at most one saved chat per conversation."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.conversation import ConversationId
from engine.domain.conversation_history import SavedChat


class SavedChatRepository(Protocol):
    async def save(self, chat: SavedChat) -> SavedChat:
        """Insert, or move the conversation's saved chat on: `through_*`, `messages`, `name`
        and `updated_at` are replaced; its id, link and `created_at` stay. Returns the row."""
        ...

    async def get(self, tenant_id: str, saved_chat_id: UUID) -> SavedChat | None: ...

    async def find_for_conversation(
        self, tenant_id: str, conversation_id: ConversationId
    ) -> SavedChat | None: ...

    async def find_by_token(self, tenant_id: str, share_token: str) -> SavedChat | None: ...

    async def list_for(self, tenant_id: str, *, limit: int) -> list[SavedChat]:
        """Last saved first."""
        ...

    async def rename(
        self, tenant_id: str, saved_chat_id: UUID, *, name: str, now: datetime
    ) -> SavedChat | None: ...

    async def delete(self, tenant_id: str, saved_chat_id: UUID) -> bool:
        """Delete it, and with it the link; the conversation stays. False: there was none."""
        ...
