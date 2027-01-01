from datetime import datetime
from uuid import UUID

from engine.domain.test_chat_transcript import TestChatTranscript
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Created, Cursor, Existing, InsertResult, Page

type Key = tuple[str, UUID]
TRANSCRIPTS: Collection[Key, TestChatTranscript] = Collection("engine.test_chat_transcript")


class MemoryTestChatTranscriptRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def save(self, transcript: TestChatTranscript) -> InsertResult[TestChatTranscript]:
        transaction = self._transaction()
        key = (transcript.tenant_id, transcript.preview_id)
        lock_or_conflict(transaction, TRANSCRIPTS, key)
        rows = transaction.rows(TRANSCRIPTS)
        if key in rows:
            return Existing(rows[key])
        rows[key] = transcript
        return Created(transcript)

    async def get(self, tenant_id: str, preview_id: UUID) -> TestChatTranscript | None:
        return self._transaction().latest_rows(TRANSCRIPTS).get((tenant_id, preview_id))

    async def list_for(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[TestChatTranscript]:
        rows = self._transaction().latest_rows(TRANSCRIPTS)
        before = UUID(after.token) if after is not None else None
        ids = sorted(
            (
                pid
                for tenant, pid in rows
                if tenant == tenant_id and (before is None or pid < before)
            ),
            reverse=True,
        )
        items = tuple(rows[(tenant_id, pid)] for pid in ids[:limit])
        more = len(ids) > limit
        return Page(items=items, next_cursor=Cursor(str(items[-1].preview_id)) if more else None)

    async def delete_ended_before(self, tenant_id: str, cutoff: datetime, *, limit: int) -> int:
        transaction = self._transaction()
        old = sorted(
            (
                (row.ended_at, key)
                for key, row in transaction.latest_rows(TRANSCRIPTS).items()
                if key[0] == tenant_id and row.is_older_than(cutoff)
            ),
            key=lambda pair: (pair[0], pair[1][1]),
        )
        deleted = 0
        for _, key in old:
            if deleted == limit:
                break
            # Like Postgres `SKIP LOCKED`: a row another unit of work holds is left for later.
            if not transaction.try_lock_latest(TRANSCRIPTS, key):
                continue
            if transaction.rows(TRANSCRIPTS).pop(key, None) is not None:
                deleted += 1
        return deleted
