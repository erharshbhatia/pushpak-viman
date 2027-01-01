"""`turn` rows ↔ `TurnRecord` (`content` may hold PII)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.turn import TurnId


def turn_to_row(turn: TurnRecord) -> dict[str, Any]:
    return {
        "turn_id": turn.turn_id,
        "tenant_id": turn.tenant_id,
        "conversation_id": turn.conversation_id,
        "channel": turn.channel,
        "direction": turn.direction.value,
        "channel_msg_id": turn.channel_msg_id,
        "content": dict(turn.content),
        "understanding": dict(turn.understanding) if turn.understanding is not None else None,
        "created_at": turn.created_at,
        "processed_at": turn.processed_at,
    }


def turn_from_row(row: RowMapping) -> TurnRecord:
    return TurnRecord(
        turn_id=TurnId(row["turn_id"]),
        tenant_id=row["tenant_id"],
        conversation_id=ConversationId(row["conversation_id"]),
        channel=row["channel"],
        direction=TurnDirection(row["direction"]),
        channel_msg_id=row["channel_msg_id"],
        content=row["content"],
        understanding=row["understanding"],
        created_at=row["created_at"],
        processed_at=row["processed_at"],
    )
