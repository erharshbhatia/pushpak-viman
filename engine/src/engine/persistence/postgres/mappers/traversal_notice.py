"""`traversal_notice` rows ↔ `TraversalNotice`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.conversation import ConversationId
from engine.domain.traversal import TraversalId
from engine.domain.traversal_notice import NoticeKind, NoticeStatus, TraversalNotice


def notice_to_row(notice: TraversalNotice) -> dict[str, Any]:
    return {
        "notice_id": notice.notice_id,
        "tenant_id": notice.tenant_id,
        "dedupe_key": notice.dedupe_key,
        "traversal_id": notice.traversal_id,
        "graph_id": notice.graph_id,
        "graph_version": notice.graph_version,
        "kind": notice.kind.value,
        "end_status": notice.end_status,
        "outcome": notice.outcome,
        "chat_status": notice.chat_status,
        "reason": notice.reason,
        "conversation_id": notice.conversation_id,
        "channel": notice.channel,
        "turn_session_id": notice.turn_session_id,
        "status": notice.status.value,
        "attempts": notice.attempts,
        "next_attempt_at": notice.next_attempt_at,
        "last_error": notice.last_error,
        "created_at": notice.created_at,
        "sent_at": notice.sent_at,
    }


def notice_from_row(row: RowMapping) -> TraversalNotice:
    conversation = row["conversation_id"]
    return TraversalNotice(
        notice_id=row["notice_id"],
        tenant_id=row["tenant_id"],
        dedupe_key=row["dedupe_key"],
        traversal_id=TraversalId(row["traversal_id"]),
        graph_id=row["graph_id"],
        graph_version=row["graph_version"],
        kind=NoticeKind(row["kind"]),
        end_status=row["end_status"],
        outcome=row["outcome"],
        chat_status=row["chat_status"],
        reason=row["reason"],
        conversation_id=ConversationId(conversation) if conversation is not None else None,
        channel=row["channel"],
        turn_session_id=row["turn_session_id"],
        status=NoticeStatus(row["status"]),
        attempts=row["attempts"],
        next_attempt_at=row["next_attempt_at"],
        last_error=row["last_error"],
        created_at=row["created_at"],
        sent_at=row["sent_at"],
    )
