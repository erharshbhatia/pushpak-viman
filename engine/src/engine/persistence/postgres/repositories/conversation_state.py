"""Postgres `ConversationStateRepository`: lease and version fence are conditional `UPDATE`s."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    ColumnElement,
    DateTime,
    Executable,
    Text,
    bindparam,
    case,
    exists,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert

from engine.domain.conversation import (
    ConfirmedCustomer,
    ConversationId,
    ConversationState,
    ConversationStateRecord,
)
from engine.domain.customer_context import CustomerRef
from engine.persistence.ports.errors import AlreadyExists, LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.conversation_state import (
    state_record_from_row,
    state_record_to_row,
    state_to_json,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import conversation_state as cs


class PostgresConversationStateRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def create(
        self, record: ConversationStateRecord
    ) -> InsertResult[ConversationStateRecord]:
        statement = (
            pg_insert(cs)
            .values(**state_record_to_row(record))
            .on_conflict_do_nothing(index_elements=[cs.c.conversation_id])
            .returning(cs.c.conversation_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(record)
        existing = await self.load(record.conversation_id)
        if existing is None:
            raise AlreadyExists(f"conversation state {record.conversation_id} already exists")
        return Existing(existing)

    async def load(self, conversation_id: ConversationId) -> ConversationStateRecord | None:
        return await self._one(select(cs).where(cs.c.conversation_id == conversation_id))

    async def confirm_customer(
        self, conversation_id: ConversationId, customer_ref: CustomerRef, *, now: datetime
    ) -> None:
        confirmed = ConfirmedCustomer(ref=customer_ref, confirmed_at=now)
        confirmation = {"confirmed_customer": confirmed.model_dump(mode="json")}
        await self._connection().execute(
            update(cs)
            .where(cs.c.conversation_id == conversation_id)
            .values(state=cs.c.state.op("||")(bindparam("confirmation", confirmation, type_=JSONB)))
        )

    async def clear_confirmation(
        self, conversation_id: ConversationId, *, confirmed_at: datetime | None
    ) -> bool:
        stored = cs.c.state["confirmed_customer"]
        if confirmed_at is None:
            # Only a legacy confirmation without a time: one made since carries its time.
            still_lapsed = func.coalesce(func.jsonb_typeof(stored), "null") != "object"
        else:
            still_lapsed = stored["confirmed_at"].astext.cast(DateTime(timezone=True)) == bindparam(
                "confirmed_at", confirmed_at, type_=DateTime(timezone=True)
            )
        statement = (
            update(cs)
            .where(cs.c.conversation_id == conversation_id, still_lapsed)
            .values(
                state=cs.c.state.op("-")(
                    bindparam("legacy_key", "confirmed_customer_ref", Text)
                ).op("-")(bindparam("timed_key", "confirmed_customer", Text))
            )
            .returning(cs.c.conversation_id)
        )
        return (await self._connection().execute(statement)).first() is not None

    async def acquire_lease(
        self, conversation_id: ConversationId, *, owner: str, until: datetime, now: datetime
    ) -> ConversationStateRecord | None:
        statement = (
            update(cs)
            .where(
                cs.c.conversation_id == conversation_id,
                cs.c.lease_owner.is_(None)
                | (cs.c.lease_expires_at < now)
                | (cs.c.lease_owner == owner),
            )
            .values(lease_owner=owner, lease_expires_at=until)
            .returning(cs)
        )
        acquired = await self._one(statement)
        if acquired is not None:
            return acquired
        found = await self._connection().execute(
            select(exists().where(cs.c.conversation_id == conversation_id))
        )
        if not found.scalar():
            raise NotFound(f"conversation state {conversation_id} does not exist")
        return None

    async def save(
        self,
        conversation_id: ConversationId,
        state: ConversationState,
        *,
        expected_version: int,
        owner: str,
        now: datetime,
    ) -> ConversationStateRecord:
        statement = (
            update(cs)
            .where(
                cs.c.conversation_id == conversation_id,
                cs.c.lease_owner == owner,
                cs.c.version == expected_version,
            )
            .values(
                state=bindparam("dialogue", state_to_json(state), type_=JSONB).op("||")(
                    func.jsonb_build_object(
                        "confirmed_customer",
                        cs.c.state["confirmed_customer"],
                        "contact",
                        bindparam("contact", state.contact.model_dump(mode="json"), type_=JSONB).op(
                            "||"
                        )(
                            func.jsonb_build_object(
                                "phone",
                                _stored_or("phone", state.contact.phone),
                                "verified_phone",
                                _stored_or("verified_phone", state.contact.verified_phone),
                            )
                        ),
                    )
                ),
                version=expected_version + 1,
                updated_at=now,
            )
            .returning(cs)
        )
        saved = await self._one(statement)
        if saved is None:
            raise LeaseLost(
                f"conversation {conversation_id}: not held by {owner} at version {expected_version}"
            )
        return saved

    async def set_contact_phone(
        self, conversation_id: ConversationId, phone: str, *, verified: bool = False
    ) -> None:
        fields = ("phone", "verified_phone") if verified else ("phone",)
        given = func.jsonb_build_object(
            *(part for name in fields for part in (name, func.to_jsonb(phone)))
        )
        statement = (
            update(cs)
            .where(cs.c.conversation_id == conversation_id)
            .values(
                state=func.jsonb_set(cs.c.state, ["contact"], cs.c.state["contact"].op("||")(given))
            )
            .returning(cs.c.conversation_id)
        )
        if (await self._connection().execute(statement)).first() is None:
            raise NotFound(f"conversation state {conversation_id} does not exist")

    async def release_lease(self, conversation_id: ConversationId, *, owner: str) -> None:
        await self._connection().execute(
            update(cs)
            .where(cs.c.conversation_id == conversation_id, cs.c.lease_owner == owner)
            .values(lease_owner=None, lease_expires_at=None)
        )

    async def _one(self, statement: Executable) -> ConversationStateRecord | None:
        row = (await self._connection().execute(statement)).first()
        return state_record_from_row(row._mapping) if row is not None else None


def _stored_or(name: str, value: str | None) -> ColumnElement[Any]:
    """The contact field `name` as stored, or `value` when the row holds none."""
    stored = cs.c.state["contact"][name]
    return case((stored.astext.is_not(None), stored), else_=bindparam(name, value, type_=JSONB))
