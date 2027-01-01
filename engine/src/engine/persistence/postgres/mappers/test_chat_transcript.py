from sqlalchemy import RowMapping

from engine.domain.preview import TargetKind, TestChatMode
from engine.domain.test_chat_transcript import TestChatTranscript, TranscriptEnd


def transcript_from_row(row: RowMapping) -> TestChatTranscript:
    return TestChatTranscript(
        preview_id=row["preview_id"],
        tenant_id=row["tenant_id"],
        mode=TestChatMode(row["mode"]),
        target_kind=TargetKind(row["target_kind"]),
        graph_id=row["graph_id"],
        target_ref=row["target_ref"],
        active=tuple(row["active"]),
        channel=row["channel"],
        fixture=row["fixture"],
        created_by=row["created_by"],
        started_at=row["started_at"],
        ended_at=row["ended_at"],
        end_reason=TranscriptEnd(row["end_reason"]),
        turns=row["turns"],
        entries=tuple(row["entries"]),
    )


def transcript_values(transcript: TestChatTranscript) -> dict[str, object]:
    # Only ended transcripts are saved.
    assert transcript.ended_at is not None
    assert transcript.end_reason is not None
    return {
        "tenant_id": transcript.tenant_id,
        "preview_id": transcript.preview_id,
        "mode": transcript.mode.value,
        "target_kind": transcript.target_kind.value,
        "graph_id": transcript.graph_id,
        "target_ref": transcript.target_ref,
        "active": list(transcript.active),
        "channel": transcript.channel,
        "fixture": transcript.fixture,
        "created_by": transcript.created_by,
        "started_at": transcript.started_at,
        "ended_at": transcript.ended_at,
        "end_reason": transcript.end_reason.value,
        "turns": transcript.turns,
        "entries": [dict(entry) for entry in transcript.entries],
    }
