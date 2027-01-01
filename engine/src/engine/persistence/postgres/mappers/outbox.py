"""`outbox` rows ↔ `OutboxMessage`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.conversation import ConversationId, OutboxMessage, OutboxStatus
from engine.domain.turn import TurnId


def outbox_to_row(message: OutboxMessage) -> dict[str, Any]:
    return {
        "outbox_id": message.outbox_id,
        "tenant_id": message.tenant_id,
        "conversation_id": message.conversation_id,
        "turn_id": message.turn_id,
        "channel": message.channel,
        "dedupe_key": message.dedupe_key,
        "payload": dict(message.payload),
        "status": message.status.value,
        "attempts": message.attempts,
        "next_attempt_at": message.next_attempt_at,
        "provider_msg_id": message.provider_msg_id,
        "last_error": message.last_error,
        "created_at": message.created_at,
        "delivered_at": message.delivered_at,
    }


def outbox_from_row(row: RowMapping) -> OutboxMessage:
    return OutboxMessage(
        outbox_id=row["outbox_id"],
        tenant_id=row["tenant_id"],
        conversation_id=ConversationId(row["conversation_id"]),
        turn_id=TurnId(row["turn_id"]),
        channel=row["channel"],
        dedupe_key=row["dedupe_key"],
        payload=row["payload"],
        status=OutboxStatus(row["status"]),
        attempts=row["attempts"],
        next_attempt_at=row["next_attempt_at"],
        provider_msg_id=row["provider_msg_id"],
        last_error=row["last_error"],
        created_at=row["created_at"],
        delivered_at=row["delivered_at"],
    )
