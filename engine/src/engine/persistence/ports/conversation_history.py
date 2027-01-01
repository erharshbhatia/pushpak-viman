"""`ConversationHistoryRepository`: read-only queries over stored chats, across tables."""

from typing import Protocol

from engine.domain.conversation import ConversationId
from engine.domain.conversation_history import ConversationFilter, ConversationSummary
from engine.persistence.ports.results import Cursor, Page


class ConversationHistoryRepository(Protocol):
    async def search(
        self,
        tenant_id: str,
        where: ConversationFilter,
        *,
        limit: int,
        after: Cursor | None = None,
    ) -> Page[ConversationSummary]:
        """Latest activity first. Raises `ValueError` for a cursor it did not issue."""
        ...

    async def count(self, tenant_id: str, where: ConversationFilter) -> int: ...

    async def get(
        self, tenant_id: str, conversation_id: ConversationId
    ) -> ConversationSummary | None: ...
