"""Memory twin of `PostgresTraversalNoticeRepository` (`SKIP LOCKED` emulated with row locks)."""

from dataclasses import replace
from datetime import datetime
from uuid import UUID

from engine.domain.traversal import TraversalId
from engine.domain.traversal_notice import NoticeStatus, TraversalNotice
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import AlreadyExists, LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

NOTICES: Collection[UUID, TraversalNotice] = Collection("engine.traversal_notice")
DEDUPE_KEYS: Collection[tuple[str, str], None] = Collection("engine.traversal_notice#dedupe")
"""Lock-only: stands in for `uq_traversal_notice_dedupe`."""

_CLAIMABLE = frozenset({NoticeStatus.PENDING, NoticeStatus.FAILED})


class MemoryTraversalNoticeRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def add(self, notice: TraversalNotice) -> InsertResult[TraversalNotice]:
        transaction = self._transaction()
        key = (notice.tenant_id, notice.dedupe_key)
        lock_or_conflict(transaction, DEDUPE_KEYS, key)
        for row in transaction.latest_rows(NOTICES).values():
            if (row.tenant_id, row.dedupe_key) == key:
                return Existing(row)
        lock_or_conflict(transaction, NOTICES, notice.notice_id)
        rows = transaction.rows(NOTICES)
        if notice.notice_id in rows:
            raise AlreadyExists(f"traversal notice {notice.notice_id} already exists")
        rows[notice.notice_id] = notice
        return Created(notice)

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[TraversalNotice]:
        transaction = self._transaction()
        due = sorted(
            (
                row
                for row in transaction.committed_rows(NOTICES).values()
                if row.status in _CLAIMABLE and row.next_attempt_at <= now
            ),
            key=lambda row: (row.next_attempt_at, row.created_at, row.notice_id),
        )
        claimed: list[TraversalNotice] = []
        for row in due:
            if len(claimed) >= limit:
                break
            if not transaction.try_lock_latest(NOTICES, row.notice_id):
                continue
            rows = transaction.rows(NOTICES)
            current = rows.get(row.notice_id)
            if current is not None and current.status in _CLAIMABLE:
                leased = replace(current, next_attempt_at=lease_until)
                rows[row.notice_id] = leased
                claimed.append(leased)
        return claimed

    async def mark_sent(
        self, notice_id: UUID, *, lease: datetime, now: datetime
    ) -> TraversalNotice:
        rows, stored = self._leased(notice_id, lease)
        sent = replace(
            stored,
            status=NoticeStatus.SENT,
            attempts=stored.attempts + 1,
            sent_at=now,
            last_error=None,
        )
        rows[notice_id] = sent
        return sent

    async def mark_failed(
        self, notice_id: UUID, *, lease: datetime, error: str, retry_at: datetime | None
    ) -> TraversalNotice:
        rows, stored = self._leased(notice_id, lease)
        failed = replace(
            stored,
            status=NoticeStatus.FAILED if retry_at is not None else NoticeStatus.DEAD,
            attempts=stored.attempts + 1,
            next_attempt_at=retry_at if retry_at is not None else stored.next_attempt_at,
            last_error=error,
        )
        rows[notice_id] = failed
        return failed

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int
    ) -> list[TraversalNotice]:
        rows = self._transaction().latest_rows(NOTICES).values()
        return sorted(
            (row for row in rows if row.traversal_id == traversal_id),
            key=lambda row: (row.created_at, row.notice_id),
        )[:limit]

    def _leased(
        self, notice_id: UUID, lease: datetime
    ) -> tuple[dict[UUID, TraversalNotice], TraversalNotice]:
        transaction = self._transaction()
        lock_or_conflict(transaction, NOTICES, notice_id)
        rows = transaction.rows(NOTICES)
        stored = rows.get(notice_id)
        if stored is None:
            raise NotFound(f"traversal notice {notice_id} does not exist")
        if stored.status not in _CLAIMABLE or stored.next_attempt_at != lease:
            raise LeaseLost(f"traversal notice {notice_id} is no longer claimed under this lease")
        return rows, stored
