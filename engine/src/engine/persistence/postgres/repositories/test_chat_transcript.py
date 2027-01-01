from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from engine.domain.test_chat_transcript import TestChatTranscript
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page
from engine.persistence.postgres.mappers.test_chat_transcript import (
    transcript_from_row,
    transcript_values,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import test_chat_transcript as table


class PostgresTestChatTranscriptRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def save(self, transcript: TestChatTranscript) -> InsertResult[TestChatTranscript]:
        result = await self._connection().execute(
            insert(table)
            .values(**transcript_values(transcript))
            .on_conflict_do_nothing()
            .returning(table.c.preview_id)
        )
        if result.first() is not None:
            return Created(transcript)
        existing = await self.get(transcript.tenant_id, transcript.preview_id)
        if existing is None:
            raise ConcurrencyConflict("test chat transcript changed concurrently")
        return Existing(existing)

    async def get(self, tenant_id: str, preview_id: UUID) -> TestChatTranscript | None:
        result = await self._connection().execute(
            select(table).where(table.c.tenant_id == tenant_id, table.c.preview_id == preview_id)
        )
        row = result.first()
        return transcript_from_row(row._mapping) if row is not None else None

    async def list_for(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[TestChatTranscript]:
        query = (
            select(table)
            .where(table.c.tenant_id == tenant_id)
            .order_by(table.c.preview_id.desc())
            .limit(limit + 1)
        )
        if after is not None:
            query = query.where(table.c.preview_id < UUID(after.token))
        rows = (await self._connection().execute(query)).all()
        items = tuple(transcript_from_row(row._mapping) for row in rows[:limit])
        more = len(rows) > limit
        return Page(items=items, next_cursor=Cursor(str(items[-1].preview_id)) if more else None)

    async def delete_ended_before(self, tenant_id: str, cutoff: datetime, *, limit: int) -> int:
        # A materialized CTE picks the batch once; `IN (subquery LIMIT n)` may run the
        # subquery again per row and delete more than `limit`.
        old = (
            select(table.c.preview_id)
            .where(table.c.tenant_id == tenant_id, table.c.ended_at < cutoff)
            .order_by(table.c.ended_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .cte("old")
            .prefix_with("MATERIALIZED")
        )
        result = await self._connection().execute(
            delete(table)
            .where(table.c.tenant_id == tenant_id, table.c.preview_id == old.c.preview_id)
            .returning(table.c.preview_id)
        )
        return len(result.all())
