"""Postgres `OutboxRepository`: enqueue dedupes on `uq_outbox_dedupe`; claims `SKIP LOCKED`."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Executable, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from engine.domain.conversation import OutboxMessage, OutboxStatus
from engine.persistence.ports.errors import AlreadyExists, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.outbox import outbox_from_row, outbox_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import outbox as ob
from engine.persistence.postgres.tables import voice_terminal_reply as terminal

_CLAIMABLE = [OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]


class PostgresOutboxRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def enqueue(self, message: OutboxMessage) -> InsertResult[OutboxMessage]:
        statement = (
            pg_insert(ob)
            .values(**outbox_to_row(message))
            .on_conflict_do_nothing(constraint="uq_outbox_dedupe")
            .returning(ob.c.outbox_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(message)
        query = select(ob).where(
            ob.c.tenant_id == message.tenant_id, ob.c.dedupe_key == message.dedupe_key
        )
        existing = await self._one(query)
        if existing is None:
            raise AlreadyExists(f"outbox row {message.outbox_id} already exists")
        return Existing(existing)

    async def get_by_dedupe_key(self, tenant_id: str, dedupe_key: str) -> OutboxMessage | None:
        return await self._one(
            select(ob).where(ob.c.tenant_id == tenant_id, ob.c.dedupe_key == dedupe_key)
        )

    async def try_lock_voice_delivery(self, tenant_id: str, call_id: str) -> bool:
        name = f"outbox:voice:{tenant_id!r}:{call_id}"
        lock = select(func.pg_try_advisory_xact_lock(func.hashtextextended(name, 0)))
        return bool((await self._connection().execute(lock)).scalar_one())

    async def voice_terminal_reply(self, tenant_id: str, call_id: str) -> UUID | None:
        query = select(terminal.c.message_id).where(
            terminal.c.tenant_id == tenant_id, terminal.c.call_id == call_id
        )
        stored: UUID | None = (await self._connection().execute(query)).scalar_one_or_none()
        return stored

    async def save_voice_terminal_reply(
        self, tenant_id: str, call_id: str, message_id: UUID
    ) -> None:
        statement = (
            pg_insert(terminal)
            .values(tenant_id=tenant_id, call_id=call_id, message_id=message_id)
            .on_conflict_do_nothing(constraint="pk_voice_terminal_reply")
        )
        await self._connection().execute(statement)

    async def claim_pending(
        self, *, channel: str, now: datetime, limit: int
    ) -> list[OutboxMessage]:
        query = (
            select(ob)
            .where(
                ob.c.channel == channel, ob.c.status.in_(_CLAIMABLE), ob.c.next_attempt_at <= now
            )
            .order_by(ob.c.next_attempt_at, ob.c.created_at, ob.c.outbox_id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await self._connection().execute(query)).all()
        return [outbox_from_row(row._mapping) for row in rows]

    async def mark_delivered(
        self, outbox_id: UUID, *, now: datetime, provider_msg_id: str | None = None
    ) -> OutboxMessage:
        return await self._update(
            outbox_id,
            status=OutboxStatus.DELIVERED.value,
            attempts=ob.c.attempts + 1,
            delivered_at=now,
            provider_msg_id=provider_msg_id,
        )

    async def mark_failed(
        self, outbox_id: UUID, *, error: str, retry_at: datetime | None
    ) -> OutboxMessage:
        values: dict[str, object] = {
            "status": (OutboxStatus.FAILED if retry_at is not None else OutboxStatus.DEAD).value,
            "attempts": ob.c.attempts + 1,
            "last_error": error,
        }
        if retry_at is not None:
            values["next_attempt_at"] = retry_at
        return await self._update(outbox_id, **values)

    async def _update(self, outbox_id: UUID, **values: object) -> OutboxMessage:
        statement = update(ob).where(ob.c.outbox_id == outbox_id).values(**values).returning(ob)
        updated = await self._one(statement)
        if updated is None:
            raise NotFound(f"outbox row {outbox_id} does not exist")
        return updated

    async def _one(self, statement: Executable) -> OutboxMessage | None:
        row = (await self._connection().execute(statement)).first()
        return outbox_from_row(row._mapping) if row is not None else None
