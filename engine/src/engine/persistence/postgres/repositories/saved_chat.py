"""Postgres `SavedChatRepository`."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, RowMapping, delete, select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.conversation import ConversationId
from engine.domain.conversation_history import SavedChat
from engine.domain.turn import TurnId
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import saved_chat as table


class PostgresSavedChatRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def save(self, chat: SavedChat) -> SavedChat:
        statement = insert(table).values(
            saved_chat_id=chat.saved_chat_id,
            tenant_id=chat.tenant_id,
            conversation_id=chat.conversation_id,
            name=chat.name,
            share_token=chat.share_token,
            through_at=chat.through_at,
            through_turn_id=chat.through_turn_id,
            messages=chat.messages,
            created_at=chat.created_at,
            updated_at=chat.updated_at,
        )
        new = statement.excluded
        result = await self._connection().execute(
            statement.on_conflict_do_update(
                index_elements=[table.c.tenant_id, table.c.conversation_id],
                set_={
                    "name": new.name,
                    "through_at": new.through_at,
                    "through_turn_id": new.through_turn_id,
                    "messages": new.messages,
                    "updated_at": new.updated_at,
                },
            ).returning(table)
        )
        return _chat(result.one()._mapping)

    async def get(self, tenant_id: str, saved_chat_id: UUID) -> SavedChat | None:
        return await self._one(tenant_id, table.c.saved_chat_id == saved_chat_id)

    async def find_for_conversation(
        self, tenant_id: str, conversation_id: ConversationId
    ) -> SavedChat | None:
        return await self._one(tenant_id, table.c.conversation_id == conversation_id)

    async def find_by_token(self, tenant_id: str, share_token: str) -> SavedChat | None:
        return await self._one(tenant_id, table.c.share_token == share_token)

    async def list_for(self, tenant_id: str, *, limit: int) -> list[SavedChat]:
        result = await self._connection().execute(
            select(table)
            .where(table.c.tenant_id == tenant_id)
            .order_by(table.c.updated_at.desc(), table.c.saved_chat_id.desc())
            .limit(limit)
        )
        return [_chat(row._mapping) for row in result]

    async def rename(
        self, tenant_id: str, saved_chat_id: UUID, *, name: str, now: datetime
    ) -> SavedChat | None:
        result = await self._connection().execute(
            update(table)
            .where(table.c.tenant_id == tenant_id, table.c.saved_chat_id == saved_chat_id)
            .values(name=name, updated_at=now)
            .returning(table)
        )
        row = result.first()
        return None if row is None else _chat(row._mapping)

    async def delete(self, tenant_id: str, saved_chat_id: UUID) -> bool:
        result = await self._connection().execute(
            delete(table)
            .where(table.c.tenant_id == tenant_id, table.c.saved_chat_id == saved_chat_id)
            .returning(table.c.saved_chat_id)
        )
        return result.first() is not None

    async def _one(self, tenant_id: str, condition: ColumnElement[bool]) -> SavedChat | None:
        result = await self._connection().execute(
            select(table).where(table.c.tenant_id == tenant_id, condition)
        )
        row = result.first()
        return None if row is None else _chat(row._mapping)


def _chat(row: RowMapping) -> SavedChat:
    return SavedChat(
        saved_chat_id=row["saved_chat_id"],
        tenant_id=row["tenant_id"],
        conversation_id=ConversationId(row["conversation_id"]),
        name=row["name"],
        share_token=row["share_token"],
        through_at=row["through_at"],
        through_turn_id=TurnId(row["through_turn_id"]),
        messages=row["messages"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
