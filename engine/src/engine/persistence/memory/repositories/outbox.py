"""Memory twin of `PostgresOutboxRepository` (`SKIP LOCKED` emulated with row locks)."""

from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.conversation import OutboxMessage, OutboxStatus
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

OUTBOX: Collection[UUID, OutboxMessage] = Collection("engine.outbox")
VOICE_TERMINAL: Collection[tuple[str, str], UUID] = Collection("engine.voice_terminal_reply")
DEDUPE_KEYS: Collection[tuple[str, str], None] = Collection("engine.outbox#dedupe")
"""Lock-only: stands in for `uq_outbox_dedupe`."""

_CLAIMABLE = frozenset({OutboxStatus.PENDING, OutboxStatus.FAILED})


class MemoryOutboxRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def enqueue(self, message: OutboxMessage) -> InsertResult[OutboxMessage]:
        transaction = self._transaction()
        lock_or_conflict(transaction, DEDUPE_KEYS, (message.tenant_id, message.dedupe_key))
        for row in transaction.latest_rows(OUTBOX).values():
            if (row.tenant_id, row.dedupe_key) == (message.tenant_id, message.dedupe_key):
                return Existing(row)
        lock_or_conflict(transaction, OUTBOX, message.outbox_id)
        rows = transaction.rows(OUTBOX)
        if message.outbox_id in rows:
            raise AlreadyExists(f"outbox row {message.outbox_id} already exists")
        rows[message.outbox_id] = message
        return Created(message)

    async def get_by_dedupe_key(self, tenant_id: str, dedupe_key: str) -> OutboxMessage | None:
        for row in self._transaction().latest_rows(OUTBOX).values():
            if (row.tenant_id, row.dedupe_key) == (tenant_id, dedupe_key):
                return row
        return None

    async def try_lock_voice_delivery(self, tenant_id: str, call_id: str) -> bool:
        return self._transaction().try_lock_latest(VOICE_TERMINAL, (tenant_id, call_id))

    async def voice_terminal_reply(self, tenant_id: str, call_id: str) -> UUID | None:
        return self._transaction().latest_rows(VOICE_TERMINAL).get((tenant_id, call_id))

    async def save_voice_terminal_reply(
        self, tenant_id: str, call_id: str, message_id: UUID
    ) -> None:
        transaction = self._transaction()
        key = (tenant_id, call_id)
        lock_or_conflict(transaction, VOICE_TERMINAL, key)
        transaction.rows(VOICE_TERMINAL).setdefault(key, message_id)

    async def claim_pending(
        self, *, channel: str, now: datetime, limit: int
    ) -> list[OutboxMessage]:
        transaction = self._transaction()
        due = sorted(
            (
                row
                for row in transaction.committed_rows(OUTBOX).values()
                if row.channel == channel
                and row.status in _CLAIMABLE
                and row.next_attempt_at <= now
            ),
            key=lambda row: (row.next_attempt_at, row.created_at, row.outbox_id),
        )
        claimed: list[OutboxMessage] = []
        for row in due:
            if len(claimed) >= limit:
                break
            if not transaction.try_lock_latest(OUTBOX, row.outbox_id):
                continue
            current = transaction.rows(OUTBOX).get(row.outbox_id)
            if current is not None and current.status in _CLAIMABLE:
                claimed.append(current)
        return claimed

    async def mark_delivered(
        self, outbox_id: UUID, *, now: datetime, provider_msg_id: str | None = None
    ) -> OutboxMessage:
        rows, stored = self._locked(outbox_id)
        delivered = replace(
            stored,
            status=OutboxStatus.DELIVERED,
            attempts=stored.attempts + 1,
            delivered_at=now,
            provider_msg_id=provider_msg_id,
        )
        rows[outbox_id] = delivered
        return delivered

    async def mark_failed(
        self, outbox_id: UUID, *, error: str, retry_at: datetime | None
    ) -> OutboxMessage:
        rows, stored = self._locked(outbox_id)
        failed = replace(
            stored,
            status=OutboxStatus.FAILED if retry_at is not None else OutboxStatus.DEAD,
            attempts=stored.attempts + 1,
            next_attempt_at=retry_at if retry_at is not None else stored.next_attempt_at,
            last_error=error,
        )
        rows[outbox_id] = failed
        return failed

    def _locked(self, outbox_id: UUID) -> tuple[dict[UUID, OutboxMessage], OutboxMessage]:
        transaction = self._transaction()
        lock_or_conflict(transaction, OUTBOX, outbox_id)
        rows = transaction.rows(OUTBOX)
        stored = rows.get(outbox_id)
        if stored is None:
            raise NotFound(f"outbox row {outbox_id} does not exist")
        return rows, stored
