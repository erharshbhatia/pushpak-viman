"""`conversation` rows ↔ `Conversation`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.conversation import (
    Conversation,
    ConversationId,
    ConversationOwner,
    ConversationStatus,
)


def conversation_to_row(conversation: Conversation) -> dict[str, Any]:
    return {
        "conversation_id": conversation.conversation_id,
        "tenant_id": conversation.tenant_id,
        "contact_id": conversation.contact_id,
        "channel": conversation.channel,
        "status": conversation.status.value,
        "owner": conversation.owner.value,
        "language": conversation.language,
        "started_at": conversation.started_at,
        "last_turn_at": conversation.last_turn_at,
        "closed_at": conversation.closed_at,
        "channel_session_id": conversation.channel_session_id,
        "channel_session_received_at": conversation.channel_session_received_at,
    }


def conversation_from_row(row: RowMapping) -> Conversation:
    return Conversation(
        conversation_id=ConversationId(row["conversation_id"]),
        tenant_id=row["tenant_id"],
        contact_id=row["contact_id"],
        channel=row["channel"],
        status=ConversationStatus(row["status"]),
        owner=ConversationOwner(row["owner"]),
        language=row["language"],
        started_at=row["started_at"],
        last_turn_at=row["last_turn_at"],
        closed_at=row["closed_at"],
        channel_session_id=row["channel_session_id"],
        channel_session_received_at=row["channel_session_received_at"],
    )
