"""`ConversationRepository` (`conversation`): one open conversation per contact."""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.conversation import Conversation, ConversationId, ConversationOwner
from engine.persistence.ports.results import InsertResult


class ConversationRepository(Protocol):
    async def open(self, conversation: Conversation) -> InsertResult[Conversation]:
        """Insert a conversation. At most one open conversation per contact
        (`uq_conversation_open_per_contact`): if the contact already has one, nothing is
        inserted and the open one is returned as `Existing`. A concurrent unit of work opening
        one for the same contact may make this raise `ConcurrencyConflict`; retry."""
        ...

    async def get(self, conversation_id: ConversationId) -> Conversation | None: ...

    async def find_open_for_contact(self, contact_id: UUID) -> Conversation | None:
        """The contact's open conversation, if any."""
        ...

    async def find_by_channel_session(
        self, tenant_id: str, session_id: UUID
    ) -> Conversation | None: ...

    async def lock_channel_session_routing(self, contact_id: UUID, session_id: UUID) -> None:
        """Serialize channel session registration and handover until commit."""
        ...

    async def attach_channel_session(
        self, conversation_id: ConversationId, session_id: UUID, *, received_at: datetime
    ) -> Conversation: ...

    async def set_owner(
        self, conversation_id: ConversationId, *, owner: ConversationOwner
    ) -> Conversation:
        """Hand the conversation to an agent or back to the automation. Raises `NotFound`."""
        ...

    async def touch(self, conversation_id: ConversationId, *, last_turn_at: datetime) -> None:
        """Record the time of the latest turn. Raises `NotFound`."""
        ...

    async def close(self, conversation_id: ConversationId, *, now: datetime) -> Conversation:
        """Close the conversation (idempotent for a closed one). Raises `NotFound`."""
        ...
