"""Memory twin of `PostgresConversationRepository`."""

from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.conversation import (
    Conversation,
    ConversationId,
    ConversationOwner,
    ConversationStatus,
)
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

CONVERSATIONS: Collection[ConversationId, Conversation] = Collection("engine.conversation")
OPEN_PER_CONTACT: Collection[UUID, None] = Collection("engine.conversation#open")
"""Lock-only: stands in for `uq_conversation_open_per_contact`."""
CHANNEL_SESSION: Collection[UUID, None] = Collection("engine.conversation#channel_session")


class MemoryConversationRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def open(self, conversation: Conversation) -> InsertResult[Conversation]:
        transaction = self._transaction()
        if conversation.status is ConversationStatus.OPEN:
            lock_or_conflict(transaction, OPEN_PER_CONTACT, conversation.contact_id)
        if conversation.channel_session_id is not None:
            lock_or_conflict(transaction, CHANNEL_SESSION, conversation.channel_session_id)
            session = await self.find_by_channel_session(
                conversation.tenant_id, conversation.channel_session_id
            )
            if session is not None:
                return Existing(session)
        if conversation.status is ConversationStatus.OPEN:
            existing = await self.find_open_for_contact(conversation.contact_id)
            if existing is not None:
                return Existing(existing)
        lock_or_conflict(transaction, CONVERSATIONS, conversation.conversation_id)
        rows = transaction.rows(CONVERSATIONS)
        if conversation.conversation_id in rows:
            raise AlreadyExists(f"conversation {conversation.conversation_id} already exists")
        rows[conversation.conversation_id] = conversation
        return Created(conversation)

    async def get(self, conversation_id: ConversationId) -> Conversation | None:
        return self._transaction().latest_rows(CONVERSATIONS).get(conversation_id)

    async def find_open_for_contact(self, contact_id: UUID) -> Conversation | None:
        for row in self._transaction().latest_rows(CONVERSATIONS).values():
            if row.contact_id == contact_id and row.status is ConversationStatus.OPEN:
                return row
        return None

    async def find_by_channel_session(
        self, tenant_id: str, session_id: UUID
    ) -> Conversation | None:
        for row in self._transaction().latest_rows(CONVERSATIONS).values():
            if row.tenant_id == tenant_id and row.channel_session_id == session_id:
                return row
        return None

    async def lock_channel_session_routing(self, contact_id: UUID, session_id: UUID) -> None:
        transaction = self._transaction()
        lock_or_conflict(transaction, OPEN_PER_CONTACT, contact_id)
        lock_or_conflict(transaction, CHANNEL_SESSION, session_id)

    async def attach_channel_session(
        self, conversation_id: ConversationId, session_id: UUID, *, received_at: datetime
    ) -> Conversation:
        rows, stored = self._locked(conversation_id)
        updated = replace(
            stored, channel_session_id=session_id, channel_session_received_at=received_at
        )
        rows[conversation_id] = updated
        return updated

    async def set_owner(
        self, conversation_id: ConversationId, *, owner: ConversationOwner
    ) -> Conversation:
        rows, stored = self._locked(conversation_id)
        updated = replace(stored, owner=owner)
        rows[conversation_id] = updated
        return updated

    async def touch(self, conversation_id: ConversationId, *, last_turn_at: datetime) -> None:
        rows, stored = self._locked(conversation_id)
        rows[conversation_id] = replace(stored, last_turn_at=last_turn_at)

    async def close(self, conversation_id: ConversationId, *, now: datetime) -> Conversation:
        rows, stored = self._locked(conversation_id)
        if stored.status is ConversationStatus.CLOSED:
            return stored
        closed = replace(stored, status=ConversationStatus.CLOSED, closed_at=now)
        rows[conversation_id] = closed
        return closed

    def _locked(
        self, conversation_id: ConversationId
    ) -> tuple[dict[ConversationId, Conversation], Conversation]:
        transaction = self._transaction()
        lock_or_conflict(transaction, CONVERSATIONS, conversation_id)
        rows = transaction.rows(CONVERSATIONS)
        stored = rows.get(conversation_id)
        if stored is None:
            raise NotFound(f"conversation {conversation_id} does not exist")
        return rows, stored
