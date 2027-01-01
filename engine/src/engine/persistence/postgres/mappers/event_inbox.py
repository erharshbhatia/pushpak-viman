"""`event_inbox` rows ↔ `InboxEvent` (payload values via the value codec; PII possible)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.inbox import EventKind, InboxEvent, InboxStatus
from engine.domain.values import ValueDecodeError, decode_value, encode_value
from engine.expr.unknown import Unknown, Value


def inbox_to_row(event: InboxEvent) -> dict[str, Any]:
    return {
        "inbox_id": event.inbox_id,
        "tenant_id": event.tenant_id,
        "source": event.source,
        "event_id": event.event_id,
        "kind": event.kind.value,
        "correlation_key": event.correlation_key,
        "status": event.status.value,
        "traversal_id": event.traversal_id,
        "payload": {key: encode_value(value) for key, value in event.payload.items()},
        "received_at": event.received_at,
        "matched_at": event.matched_at,
        "expires_at": event.expires_at,
    }


def inbox_from_row(row: RowMapping) -> InboxEvent:
    payload: dict[str, Value] = {}
    for key, raw in row["payload"].items():
        value = decode_value(raw)
        if isinstance(value, Unknown):
            raise ValueDecodeError(f"inbox payload {key!r} cannot be UNKNOWN")
        payload[key] = value
    return InboxEvent(
        inbox_id=row["inbox_id"],
        tenant_id=row["tenant_id"],
        source=row["source"],
        event_id=row["event_id"],
        kind=EventKind(row["kind"]),
        correlation_key=row["correlation_key"],
        status=InboxStatus(row["status"]),
        traversal_id=row["traversal_id"],
        payload=payload,
        received_at=row["received_at"],
        matched_at=row["matched_at"],
        expires_at=row["expires_at"],
    )
