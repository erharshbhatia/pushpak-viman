from datetime import datetime
from typing import Protocol

from engine.domain.conversation import ConversationId
from engine.domain.prefetch import PrefetchSnapshot


class PrefetchRepository(Protocol):
    async def load(
        self, conversation_id: ConversationId, *, now: datetime
    ) -> PrefetchSnapshot | None: ...

    async def save(self, conversation_id: ConversationId, snapshot: PrefetchSnapshot) -> None: ...

    async def invalidate(
        self, conversation_id: ConversationId, sections: frozenset[str]
    ) -> None: ...
