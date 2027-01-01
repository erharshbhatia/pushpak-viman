"""Postgres `TraversalNoticeRepository`: `add` dedupes on `uq_traversal_notice_dedupe`; claims
`SKIP LOCKED` and moves each claimed row to its lease; marks are fenced by that lease."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import Executable, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from engine.domain.traversal import TraversalId
from engine.domain.traversal_notice import NoticeStatus, TraversalNotice
from engine.persistence.ports.errors import AlreadyExists, LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.traversal_notice import notice_from_row, notice_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import traversal_notice as tn

_CLAIMABLE = [NoticeStatus.PENDING.value, NoticeStatus.FAILED.value]


class PostgresTraversalNoticeRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def add(self, notice: TraversalNotice) -> InsertResult[TraversalNotice]:
        statement = (
            pg_insert(tn)
            .values(**notice_to_row(notice))
            .on_conflict_do_nothing(constraint="uq_traversal_notice_dedupe")
            .returning(tn.c.notice_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(notice)
        existing = await self._one(
            select(tn).where(
                tn.c.tenant_id == notice.tenant_id, tn.c.dedupe_key == notice.dedupe_key
            )
        )
        if existing is None:
            raise AlreadyExists(f"traversal notice {notice.notice_id} already exists")
        return Existing(existing)

    async def claim_due(
        self, *, now: datetime, lease_until: datetime, limit: int
    ) -> list[TraversalNotice]:
        due = (
            select(tn.c.notice_id)
            .where(tn.c.status.in_(_CLAIMABLE), tn.c.next_attempt_at <= now)
            .order_by(tn.c.next_attempt_at, tn.c.created_at, tn.c.notice_id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        ids = [row.notice_id for row in (await self._connection().execute(due)).all()]
        if not ids:
            return []
        statement = (
            update(tn)
            .where(tn.c.notice_id.in_(ids))
            .values(next_attempt_at=lease_until)
            .returning(tn)
        )
        rows = (await self._connection().execute(statement)).all()
        claimed = [notice_from_row(row._mapping) for row in rows]
        return sorted(claimed, key=lambda n: ids.index(n.notice_id))

    async def mark_sent(
        self, notice_id: UUID, *, lease: datetime, now: datetime
    ) -> TraversalNotice:
        return await self._update(
            notice_id,
            lease,
            status=NoticeStatus.SENT.value,
            attempts=tn.c.attempts + 1,
            sent_at=now,
            last_error=None,
        )

    async def mark_failed(
        self, notice_id: UUID, *, lease: datetime, error: str, retry_at: datetime | None
    ) -> TraversalNotice:
        values: dict[str, object] = {
            "status": (NoticeStatus.FAILED if retry_at is not None else NoticeStatus.DEAD).value,
            "attempts": tn.c.attempts + 1,
            "last_error": error,
        }
        if retry_at is not None:
            values["next_attempt_at"] = retry_at
        return await self._update(notice_id, lease, **values)

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int
    ) -> list[TraversalNotice]:
        query = (
            select(tn)
            .where(tn.c.traversal_id == traversal_id)
            .order_by(tn.c.created_at, tn.c.notice_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [notice_from_row(row._mapping) for row in rows]

    async def _update(self, notice_id: UUID, lease: datetime, **values: object) -> TraversalNotice:
        statement = (
            update(tn)
            .where(
                tn.c.notice_id == notice_id,
                tn.c.status.in_(_CLAIMABLE),
                tn.c.next_attempt_at == lease,
            )
            .values(**values)
            .returning(tn)
        )
        updated = await self._one(statement)
        if updated is not None:
            return updated
        if await self._one(select(tn).where(tn.c.notice_id == notice_id)) is None:
            raise NotFound(f"traversal notice {notice_id} does not exist")
        raise LeaseLost(f"traversal notice {notice_id} is no longer claimed under this lease")

    async def _one(self, statement: Executable) -> TraversalNotice | None:
        row = (await self._connection().execute(statement)).first()
        return notice_from_row(row._mapping) if row is not None else None
