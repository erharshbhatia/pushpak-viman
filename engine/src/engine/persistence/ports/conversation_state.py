"""`ConversationStateRepository` (`conversation_state`): the hot dialogue state under a lease.

One writer per conversation: the turn gateway takes the lease with a
compare-and-set, the manager saves the state fenced by lease owner and version, and releases
the lease when the conversation's queued turns are drained.
"""

from datetime import datetime
from typing import Protocol

from engine.domain.conversation import (
    ConversationId,
    ConversationState,
    ConversationStateRecord,
)
from engine.domain.customer_context import CustomerRef
from engine.persistence.ports.results import InsertResult


class ConversationStateRepository(Protocol):
    async def create(
        self, record: ConversationStateRecord
    ) -> InsertResult[ConversationStateRecord]:
        """Insert the conversation's first state row; `Existing` if it already has one."""
        ...

    async def load(self, conversation_id: ConversationId) -> ConversationStateRecord | None: ...

    async def confirm_customer(
        self, conversation_id: ConversationId, customer_ref: CustomerRef, *, now: datetime
    ) -> None:
        """Merge the current turn's confirmation only (`confirmed_customer {ref,
        confirmed_at: now}`); fenced dialogue saves preserve it."""
        ...

    async def clear_confirmation(
        self, conversation_id: ConversationId, *, confirmed_at: datetime | None
    ) -> bool:
        """Remove the stored confirmation (both keys) only if it is still the one judged
        lapsed: the stored `confirmed_customer.confirmed_at` equals `confirmed_at`, or, with
        `confirmed_at` None, only the legacy key without a time is stored. Returns whether it
        was removed."""
        ...

    async def acquire_lease(
        self, conversation_id: ConversationId, *, owner: str, until: datetime, now: datetime
    ) -> ConversationStateRecord | None:
        """Take the lease if it is free, expired (`lease_expires_at < now`), or already
        `owner`'s; returns the row holding the new lease (version unchanged).

        Returns None while another owner holds an unexpired lease (a row locked by a
        concurrent unit of work counts as held). Raises `NotFound` for an unknown row."""
        ...

    async def save(
        self,
        conversation_id: ConversationId,
        state: ConversationState,
        *,
        expected_version: int,
        owner: str,
        now: datetime,
    ) -> ConversationStateRecord:
        """Replace the state (`version = expected_version + 1`, `updated_at = now`) only if
        `owner` holds the lease at `expected_version`; raises `LeaseLost` otherwise.
        Atomically preserve the stored confirmation (both keys) and non-null contact phones."""
        ...

    async def set_contact_phone(
        self, conversation_id: ConversationId, phone: str, *, verified: bool = False
    ) -> None:
        """Record `phone` as the contact's mobile number in the stored state; with `verified`
        (the channel vouched for it) also as the contact's `verified_phone`. Not fenced by the
        lease and the version is unchanged: the number is a fact about the contact, set while
        another writer may hold the conversation (the turn's own save carries it forward).
        Raises `NotFound` for an unknown row."""
        ...

    async def release_lease(self, conversation_id: ConversationId, *, owner: str) -> None:
        """Clear the lease if `owner` holds it; a lease already lost is left alone."""
        ...
