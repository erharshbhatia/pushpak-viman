"""`OutboxRepository` (`outbox`): replies waiting for channel delivery.

A reply is enqueued in the same unit of work as the conversation state and the outbound turn,
so it is never recorded without its delivery entry. Enqueue is idempotent on the dedupe key
(a reply is sent once); delivery workers claim rows with `SKIP LOCKED`.
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.conversation import OutboxMessage
from engine.persistence.ports.results import InsertResult


class OutboxRepository(Protocol):
    async def enqueue(self, message: OutboxMessage) -> InsertResult[OutboxMessage]:
        """Insert a `PENDING` row; `Existing` when `(tenant, dedupe_key)` is taken."""
        ...

    async def get_by_dedupe_key(self, tenant_id: str, dedupe_key: str) -> OutboxMessage | None:
        """The row enqueued under `dedupe_key`, if any (a reply already recorded)."""
        ...

    async def try_lock_voice_delivery(self, tenant_id: str, call_id: str) -> bool:
        """Try to serialize delivery for this call until the unit of work ends."""
        ...

    async def voice_terminal_reply(self, tenant_id: str, call_id: str) -> UUID | None:
        """The logical message ID reserved as this call's last reply."""
        ...

    async def save_voice_terminal_reply(
        self, tenant_id: str, call_id: str, message_id: UUID
    ) -> None:
        """Reserve the call's last reply while holding its delivery lock."""
        ...

    async def claim_pending(
        self, *, channel: str, now: datetime, limit: int
    ) -> list[OutboxMessage]:
        """Up to `limit` `PENDING`/`FAILED` rows of `channel` due at `now`, oldest first,
        locked for this unit of work (rows another unit of work holds are skipped)."""
        ...

    async def mark_delivered(
        self, outbox_id: UUID, *, now: datetime, provider_msg_id: str | None = None
    ) -> OutboxMessage:
        """`DELIVERED` with `delivered_at = now`. Raises `NotFound`."""
        ...

    async def mark_failed(
        self, outbox_id: UUID, *, error: str, retry_at: datetime | None
    ) -> OutboxMessage:
        """Count a failed attempt: `FAILED` due again at `retry_at`, or `DEAD` when
        `retry_at` is None (no more retries). Raises `NotFound`."""
        ...
