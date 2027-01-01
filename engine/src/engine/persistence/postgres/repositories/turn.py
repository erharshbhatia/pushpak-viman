"""Postgres `TurnRepository`: inbound dedupe on `uq_turn_inbound_msg`; pending = unprocessed."""

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import Executable, func, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.persistence.ports.errors import AlreadyExists, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.turn import turn_from_row, turn_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import CLEANED_TURN
from engine.persistence.postgres.tables import turn as tn

_IN = TurnDirection.IN.value


class PostgresTurnRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def insert_inbound(self, turn: TurnRecord) -> InsertResult[TurnRecord]:
        if turn.direction is not TurnDirection.IN or turn.channel_msg_id is None:
            raise ValueError("insert_inbound needs an inbound turn with a channel message id")
        statement = (
            pg_insert(tn)
            .values(**turn_to_row(turn))
            .on_conflict_do_nothing(
                index_elements=[tn.c.tenant_id, tn.c.channel, tn.c.channel_msg_id],
                index_where=text("direction = 'IN'"),
            )
            .returning(tn.c.turn_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(turn)
        existing = await self.find_inbound(turn.tenant_id, turn.channel, turn.channel_msg_id)
        if existing is None:
            raise AlreadyExists(f"turn {turn.turn_id} already exists")
        return Existing(existing)

    async def insert_outbound(self, turn: TurnRecord) -> TurnRecord:
        if turn.direction is not TurnDirection.OUT:
            raise ValueError("insert_outbound needs an outbound turn")
        statement = (
            pg_insert(tn)
            .values(**turn_to_row(turn))
            .on_conflict_do_nothing(index_elements=[tn.c.turn_id])
            .returning(tn.c.turn_id)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise AlreadyExists(f"turn {turn.turn_id} already exists")
        return turn

    async def get(self, turn_id: TurnId) -> TurnRecord | None:
        return await self._one(select(tn).where(tn.c.turn_id == turn_id))

    async def find_inbound(
        self, tenant_id: str, channel: str, message_id: str
    ) -> TurnRecord | None:
        return await self._one(
            select(tn).where(
                tn.c.tenant_id == tenant_id,
                tn.c.channel == channel,
                tn.c.channel_msg_id == message_id,
                tn.c.direction == _IN,
            )
        )

    async def has_outbound(self, conversation_id: ConversationId) -> bool:
        query = (
            select(tn.c.turn_id)
            .where(
                tn.c.conversation_id == conversation_id,
                tn.c.direction == TurnDirection.OUT.value,
            )
            .limit(1)
        )
        return (await self._connection().execute(query)).first() is not None

    async def lock_outbound(self, conversation_id: ConversationId) -> None:
        key = f"turn:outbound:{conversation_id}"
        await self._connection().execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))

    async def recent(
        self,
        conversation_id: ConversationId,
        *,
        limit: int,
        through: tuple[datetime, TurnId] | None = None,
    ) -> list[TurnRecord]:
        query = (
            select(tn)
            .where(tn.c.conversation_id == conversation_id)
            .order_by(tn.c.created_at.desc(), tn.c.turn_id.desc())
            .limit(limit)
        )
        if through is not None:
            query = query.where(tuple_(tn.c.created_at, tn.c.turn_id) <= tuple_(*through))
        return await self._all(query)

    async def last_inbound(
        self, conversation_id: ConversationId, *, until: datetime
    ) -> TurnRecord | None:
        query = (
            select(tn)
            .where(
                tn.c.conversation_id == conversation_id,
                tn.c.direction == _IN,
                tn.c.created_at <= until,
            )
            .order_by(tn.c.created_at.desc(), tn.c.turn_id.desc())
            .limit(1)
        )
        return await self._one(query)

    async def list_processed(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TurnId] | None,
        until: datetime,
        limit: int,
    ) -> list[TurnRecord]:
        query = select(tn).where(
            tn.c.tenant_id == tenant_id, tn.c.direction == _IN, tn.c.processed_at <= until
        )
        if after is not None:
            query = query.where(tuple_(tn.c.processed_at, tn.c.turn_id) > after)
        return await self._all(query.order_by(tn.c.processed_at, tn.c.turn_id).limit(limit))

    async def list_cleaned(
        self,
        tenant_id: str,
        *,
        after: tuple[datetime, TurnId] | None,
        until: datetime,
        limit: int,
    ) -> list[TurnRecord]:
        query = select(tn).where(
            tn.c.tenant_id == tenant_id, text(CLEANED_TURN), tn.c.created_at <= until
        )
        if after is not None:
            query = query.where(tuple_(tn.c.created_at, tn.c.turn_id) > after)
        return await self._all(query.order_by(tn.c.created_at, tn.c.turn_id).limit(limit))

    async def list_pending(
        self, conversation_id: ConversationId, *, limit: int
    ) -> list[TurnRecord]:
        query = (
            select(tn)
            .where(
                tn.c.conversation_id == conversation_id,
                tn.c.direction == _IN,
                tn.c.processed_at.is_(None),
            )
            .order_by(tn.c.created_at, tn.c.turn_id)
            .limit(limit)
        )
        return await self._all(query)

    async def mark_processed(
        self,
        turn_id: TurnId,
        *,
        now: datetime,
        understanding: Mapping[str, JsonValue] | None = None,
    ) -> TurnRecord:
        values: dict[str, object] = {"processed_at": now}
        if understanding is not None:
            values["understanding"] = dict(understanding)
        statement = (
            update(tn)
            .where(tn.c.turn_id == turn_id, tn.c.direction == _IN)
            .values(**values)
            .returning(tn)
        )
        updated = await self._one(statement)
        if updated is None:
            raise NotFound(f"inbound turn {turn_id} does not exist")
        return updated

    async def record_plan(
        self, turn_id: TurnId, *, understanding: Mapping[str, JsonValue]
    ) -> TurnRecord:
        statement = (
            update(tn)
            .where(tn.c.turn_id == turn_id, tn.c.direction == _IN, tn.c.processed_at.is_(None))
            .values(understanding=dict(understanding))
            .returning(tn)
        )
        updated = await self._one(statement)
        if updated is None:
            raise NotFound(f"inbound turn {turn_id} does not exist or is processed")
        return updated

    async def _one(self, statement: Executable) -> TurnRecord | None:
        row = (await self._connection().execute(statement)).first()
        return turn_from_row(row._mapping) if row is not None else None

    async def _all(self, statement: Executable) -> list[TurnRecord]:
        rows = (await self._connection().execute(statement)).all()
        return [turn_from_row(row._mapping) for row in rows]
