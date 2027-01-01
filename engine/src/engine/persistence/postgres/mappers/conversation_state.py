"""`conversation_state` rows ↔ `ConversationStateRecord` (state stored whole as JSON)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.conversation import (
    ConversationId,
    ConversationState,
    ConversationStateRecord,
)


def state_to_json(state: ConversationState) -> dict[str, Any]:
    return state.model_dump(mode="json")


def state_record_to_row(record: ConversationStateRecord) -> dict[str, Any]:
    return {
        "conversation_id": record.conversation_id,
        "tenant_id": record.tenant_id,
        "version": record.version,
        "lease_owner": record.lease_owner,
        "lease_expires_at": record.lease_expires_at,
        "state": state_to_json(record.state),
        "updated_at": record.updated_at,
    }


def state_record_from_row(row: RowMapping) -> ConversationStateRecord:
    return ConversationStateRecord(
        conversation_id=ConversationId(row["conversation_id"]),
        tenant_id=row["tenant_id"],
        version=row["version"],
        state=ConversationState.model_validate(row["state"]),
        updated_at=row["updated_at"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
    )
