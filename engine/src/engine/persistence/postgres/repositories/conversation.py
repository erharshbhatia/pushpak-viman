"""Postgres `ConversationRepository`: one open conversation per contact (partial unique)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Executable, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from engine.domain.conversation import (
    Conversation,
    ConversationId,
    ConversationOwner,
    ConversationStatus,
)
from engine.persistence.ports.errors import AlreadyExists, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.conversation import (
    conversation_from_row,
    conversation_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import conversation as cv

_OPEN = ConversationStatus.OPEN.value


class PostgresConversationRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def open(self, conversation: Conversation) -> InsertResult[Conversation]:
        statement = (
            pg_insert(cv)
            .values(**conversation_to_row(conversation))
            .on_conflict_do_nothing()
            .returning(cv.c.conversation_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(conversation)
        if conversation.channel_session_id is not None:
            session = await self.find_by_channel_session(
                conversation.tenant_id, conversation.channel_session_id
            )
            if session is not None:
                return Existing(session)
        existing = (
            await self.find_open_for_contact(conversation.contact_id)
            if conversation.status is ConversationStatus.OPEN
            else None
        )
        if existing is None:
            raise AlreadyExists(f"conversation {conversation.conversation_id} already exists")
        return Existing(existing)

    async def get(self, conversation_id: ConversationId) -> Conversation | None:
        return await self._one(select(cv).where(cv.c.conversation_id == conversation_id))

    async def find_open_for_contact(self, contact_id: UUID) -> Conversation | None:
        return await self._one(
            select(cv).where(cv.c.contact_id == contact_id, cv.c.status == _OPEN)
        )

    async def find_by_channel_session(
        self, tenant_id: str, session_id: UUID
    ) -> Conversation | None:
        return await self._one(
            select(cv).where(cv.c.tenant_id == tenant_id, cv.c.channel_session_id == session_id)
        )

    async def lock_channel_session_routing(self, contact_id: UUID, session_id: UUID) -> None:
        for key in (f"conversation:contact:{contact_id}", f"conversation:session:{session_id}"):
            await self._connection().execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))

    async def attach_channel_session(
        self, conversation_id: ConversationId, session_id: UUID, *, received_at: datetime
    ) -> Conversation:
        return await self._update(
            conversation_id, channel_session_id=session_id, channel_session_received_at=received_at
        )

    async def set_owner(
        self, conversation_id: ConversationId, *, owner: ConversationOwner
    ) -> Conversation:
        return await self._update(conversation_id, owner=owner.value)

    async def touch(self, conversation_id: ConversationId, *, last_turn_at: datetime) -> None:
        await self._update(conversation_id, last_turn_at=last_turn_at)

    async def close(self, conversation_id: ConversationId, *, now: datetime) -> Conversation:
        statement = (
            update(cv)
            .where(cv.c.conversation_id == conversation_id, cv.c.status == _OPEN)
            .values(status=ConversationStatus.CLOSED.value, closed_at=now)
            .returning(cv)
        )
        closed = await self._one(statement)
        if closed is not None:
            return closed
        stored = await self.get(conversation_id)
        if stored is None:
            raise NotFound(f"conversation {conversation_id} does not exist")
        return stored

    async def _update(self, conversation_id: ConversationId, **values: object) -> Conversation:
        statement = (
            update(cv).where(cv.c.conversation_id == conversation_id).values(**values).returning(cv)
        )
        updated = await self._one(statement)
        if updated is None:
            raise NotFound(f"conversation {conversation_id} does not exist")
        return updated

    async def _one(self, statement: Executable) -> Conversation | None:
        row = (await self._connection().execute(statement)).first()
        return conversation_from_row(row._mapping) if row is not None else None
