"""`TestChatTranscriptRepository` on both backends: saved once, read by id, listed
newest first in pages, tenant-scoped, and deleted after the retention in bounded batches."""

from dataclasses import replace
from datetime import timedelta
from uuid import UUID

from engine.domain import preview
from engine.domain.preview import TargetKind
from engine.domain.test_chat_transcript import TestChatTranscript, TranscriptEnd
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWorkFactory
from tests.persistence.contracts.builders import AT, TENANT


def _transcript(n: int, *, tenant: str = TENANT, ended_days_ago: int = 0) -> TestChatTranscript:
    ended = AT - timedelta(days=ended_days_ago)
    return TestChatTranscript(
        preview_id=UUID(f"0192f000-0000-7000-8000-{n:012d}"),
        tenant_id=tenant,
        mode=preview.TestChatMode.CONNECTED,
        target_kind=TargetKind.VERSION,
        graph_id="toy_survey",
        target_ref="toy_survey@2",
        active=("toy_survey@2", "other@1"),
        channel="web",
        fixture=None,
        created_by="author",
        started_at=ended - timedelta(minutes=5),
        ended_at=ended,
        end_reason=TranscriptEnd.CLOSED,
        turns=3,
        entries=(
            {"conversation_id": "c", "turn_id": "1", "direction": "IN", "text": "hi"},
            {"conversation_id": "c", "turn_id": "2", "direction": "OUT", "message": {"x": [1]}},
        ),
    )


async def test_a_transcript_is_saved_once_and_read_back_whole(
    uow_factory: UnitOfWorkFactory,
) -> None:
    row = _transcript(1)
    async with uow_factory() as uow:
        assert await uow.test_chat_transcripts.save(row) == Created(row)
        await uow.commit()
    async with uow_factory() as uow:
        store = uow.test_chat_transcripts
        assert await store.save(replace(row, turns=9)) == Existing(row)
        assert await store.get(TENANT, row.preview_id) == row
        assert await store.get("other", row.preview_id) is None


async def test_transcripts_list_newest_first_in_pages_per_tenant(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        for n in (1, 3, 2):
            await uow.test_chat_transcripts.save(_transcript(n))
        await uow.test_chat_transcripts.save(_transcript(4, tenant="other"))
        await uow.commit()
    async with uow_factory() as uow:
        store = uow.test_chat_transcripts
        first = await store.list_for(TENANT, limit=2)
        assert [int(str(row.preview_id)[-1]) for row in first.items] == [3, 2]
        assert first.next_cursor is not None
        rest = await store.list_for(TENANT, limit=2, after=first.next_cursor)
        assert [int(str(row.preview_id)[-1]) for row in rest.items] == [1]
        assert rest.next_cursor is None


async def test_transcripts_past_the_cutoff_are_deleted_in_bounded_batches(
    uow_factory: UnitOfWorkFactory,
) -> None:
    async with uow_factory() as uow:
        store = uow.test_chat_transcripts
        await store.save(_transcript(1, ended_days_ago=40))
        await store.save(_transcript(2, ended_days_ago=35))
        await store.save(_transcript(3, ended_days_ago=1))
        await store.save(_transcript(4, tenant="other", ended_days_ago=40))
        await uow.commit()
    cutoff = AT - timedelta(days=30)
    async with uow_factory() as uow:
        assert await uow.test_chat_transcripts.delete_ended_before(TENANT, cutoff, limit=1) == 1
        # The oldest goes first.
        assert await uow.test_chat_transcripts.get(TENANT, _transcript(1).preview_id) is None
        assert await uow.test_chat_transcripts.get(TENANT, _transcript(2).preview_id) is not None
        assert await uow.test_chat_transcripts.delete_ended_before(TENANT, cutoff, limit=5) == 1
        assert await uow.test_chat_transcripts.delete_ended_before(TENANT, cutoff, limit=5) == 0
        await uow.commit()
    async with uow_factory() as uow:
        left = await uow.test_chat_transcripts.list_for(TENANT, limit=10)
        assert [int(str(row.preview_id)[-1]) for row in left.items] == [3]
        assert (await uow.test_chat_transcripts.list_for("other", limit=10)).items != ()
