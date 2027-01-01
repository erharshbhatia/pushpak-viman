"""`EventInboxRepository` (`event_inbox`): webhook dedupe and the unmatched-event hold.

Routing decisions (which traversal, which signal) belong to event intake; the repository
stores events, finds unmatched ones by key, and changes their status.
"""

from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.inbox import InboxEvent
from engine.persistence.ports.results import InsertResult


class EventInboxRepository(Protocol):
    async def store(self, event: InboxEvent) -> InsertResult[InboxEvent]:
        """Insert if `(tenant_id, source, event_id)` is new (`Created`); otherwise return the
        stored event (`Existing`) and change nothing."""
        ...

    async def get(self, inbox_id: UUID) -> InboxEvent | None: ...

    async def lock_key(self, tenant_id: str, *, correlation_source: str, key: str) -> None:
        """Serialize, until the unit of work ends, every intake and early-event delivery for
        one correlation key (an event stored while its correlation is being
        registered is never stranded). Postgres: a transaction advisory lock (waits); the
        memory twin raises `ConcurrencyConflict` when another unit of work holds it."""
        ...

    async def mark_matched(
        self, inbox_id: UUID, *, traversal_id: UUID, now: datetime
    ) -> InboxEvent:
        """Mark an `UNMATCHED` (or `RECEIVED`) event delivered to `traversal_id`. Raises
        `NotFound` for an unknown id and `ConcurrencyConflict` if it is already `MATCHED` or
        `EXPIRED` (an event is delivered at most once)."""
        ...

    async def list_unmatched_by_key(
        self, tenant_id: str, *, source: str, correlation_key: str, limit: int
    ) -> list[InboxEvent]:
        """`UNMATCHED` events of one source and key, oldest first (early-event delivery on
        correlation registration)."""
        ...

    async def expire_unmatched(self, *, now: datetime, limit: int) -> list[InboxEvent]:
        """Mark up to `limit` `UNMATCHED` events with `expires_at <= now` as `EXPIRED` and
        return them (oldest expiry first)."""
        ...

    async def list_expired(self, tenant_id: str, *, limit: int) -> list[InboxEvent]:
        """`EXPIRED` events, newest first: the operators' reconciliation list."""
        ...
