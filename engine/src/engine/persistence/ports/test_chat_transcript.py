from datetime import datetime
from typing import Protocol
from uuid import UUID

from engine.domain.test_chat_transcript import TestChatTranscript
from engine.persistence.ports.results import Cursor, InsertResult, Page


class TestChatTranscriptRepository(Protocol):
    """Saved test chat transcripts. Written once, when a test chat ends."""

    async def save(self, transcript: TestChatTranscript) -> InsertResult[TestChatTranscript]:
        """Insert an ended transcript; one already saved for the preview is kept (`Existing`)."""
        ...

    async def get(self, tenant_id: str, preview_id: UUID) -> TestChatTranscript | None: ...

    async def list_for(
        self, tenant_id: str, *, limit: int, after: Cursor | None = None
    ) -> Page[TestChatTranscript]:
        """Newest first (preview ids are UUIDv7, so by start time); `after` is the last id
        of the previous page."""
        ...

    async def delete_ended_before(self, tenant_id: str, cutoff: datetime, *, limit: int) -> int:
        """Delete up to `limit` transcripts that ended before `cutoff`; returns how many."""
        ...
