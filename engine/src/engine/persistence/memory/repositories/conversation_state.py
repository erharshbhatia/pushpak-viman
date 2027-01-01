"""Memory twin of `PostgresConversationStateRepository` (row-lock emulation)."""

from dataclasses import replace
from datetime import datetime

from engine.domain.conversation import (
    ConfirmedCustomer,
    ConversationId,
    ConversationState,
    ConversationStateRecord,
)
from engine.domain.customer_context import CustomerRef
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

STATES: Collection[ConversationId, ConversationStateRecord] = Collection(
    "engine.conversation_state"
)


class MemoryConversationStateRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def create(
        self, record: ConversationStateRecord
    ) -> InsertResult[ConversationStateRecord]:
        transaction = self._transaction()
        lock_or_conflict(transaction, STATES, record.conversation_id)
        rows = transaction.rows(STATES)
        existing = rows.get(record.conversation_id)
        if existing is not None:
            return Existing(existing)
        rows[record.conversation_id] = record
        return Created(record)

    async def load(self, conversation_id: ConversationId) -> ConversationStateRecord | None:
        return self._transaction().latest_rows(STATES).get(conversation_id)

    async def confirm_customer(
        self, conversation_id: ConversationId, customer_ref: CustomerRef, *, now: datetime
    ) -> None:
        transaction = self._transaction()
        lock_or_conflict(transaction, STATES, conversation_id)
        rows = transaction.rows(STATES)
        stored = rows.get(conversation_id)
        if stored is not None:
            state = stored.state.model_copy(
                update={"confirmed_customer": ConfirmedCustomer(ref=customer_ref, confirmed_at=now)}
            )
            rows[conversation_id] = replace(stored, state=state)

    async def clear_confirmation(
        self, conversation_id: ConversationId, *, confirmed_at: datetime | None
    ) -> bool:
        transaction = self._transaction()
        lock_or_conflict(transaction, STATES, conversation_id)
        rows = transaction.rows(STATES)
        stored = rows.get(conversation_id)
        if stored is None:
            return False
        held = stored.state.confirmed_customer
        if (held.confirmed_at if held is not None else None) != confirmed_at:
            return False
        state = stored.state.model_copy(update={"confirmed_customer": None})
        rows[conversation_id] = replace(stored, state=state)
        return True

    async def acquire_lease(
        self, conversation_id: ConversationId, *, owner: str, until: datetime, now: datetime
    ) -> ConversationStateRecord | None:
        transaction = self._transaction()
        if not transaction.try_lock_latest(STATES, conversation_id):
            return None
        rows = transaction.rows(STATES)
        stored = rows.get(conversation_id)
        if stored is None:
            raise NotFound(f"conversation state {conversation_id} does not exist")
        expires = stored.lease_expires_at
        is_free = stored.lease_owner is None or (expires is not None and expires < now)
        if not is_free and stored.lease_owner != owner:
            return None
        leased = replace(stored, lease_owner=owner, lease_expires_at=until)
        rows[conversation_id] = leased
        return leased

    async def save(
        self,
        conversation_id: ConversationId,
        state: ConversationState,
        *,
        expected_version: int,
        owner: str,
        now: datetime,
    ) -> ConversationStateRecord:
        transaction = self._transaction()
        if not transaction.try_lock_latest(STATES, conversation_id):
            raise LeaseLost(f"conversation {conversation_id} is being written by another owner")
        rows = transaction.rows(STATES)
        stored = rows.get(conversation_id)
        if stored is None or stored.lease_owner != owner:
            raise LeaseLost(f"conversation {conversation_id}: lease is not held by {owner}")
        if stored.version != expected_version:
            raise LeaseLost(f"conversation {conversation_id}: version is not {expected_version}")
        dialogue = state.model_copy(
            update={
                "confirmed_customer": stored.state.confirmed_customer,
                "contact": state.contact.model_copy(
                    update={
                        "phone": stored.state.contact.phone
                        if stored.state.contact.phone is not None
                        else state.contact.phone,
                        "verified_phone": stored.state.contact.verified_phone
                        or state.contact.verified_phone,
                    }
                ),
            }
        )
        saved = replace(stored, state=dialogue, version=expected_version + 1, updated_at=now)
        rows[conversation_id] = saved
        return saved

    async def set_contact_phone(
        self, conversation_id: ConversationId, phone: str, *, verified: bool = False
    ) -> None:
        transaction = self._transaction()
        lock_or_conflict(transaction, STATES, conversation_id)
        rows = transaction.rows(STATES)
        stored = rows.get(conversation_id)
        if stored is None:
            raise NotFound(f"conversation state {conversation_id} does not exist")
        update = {"phone": phone, "verified_phone": phone} if verified else {"phone": phone}
        contact = stored.state.contact.model_copy(update=update)
        rows[conversation_id] = replace(
            stored, state=stored.state.model_copy(update={"contact": contact})
        )

    async def release_lease(self, conversation_id: ConversationId, *, owner: str) -> None:
        transaction = self._transaction()
        if not transaction.try_lock_latest(STATES, conversation_id):
            return
        rows = transaction.rows(STATES)
        stored = rows.get(conversation_id)
        if stored is None or stored.lease_owner != owner:
            return
        rows[conversation_id] = replace(stored, lease_owner=None, lease_expires_at=None)
