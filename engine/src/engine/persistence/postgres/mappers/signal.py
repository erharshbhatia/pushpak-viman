"""`traversal_signal` rows ↔ `StoredSignal` (payload values via the value codec)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.values import ValueDecodeError, decode_value, encode_value
from engine.expr.unknown import Unknown, Value


def signal_to_row(stored: StoredSignal) -> dict[str, Any]:
    signal = stored.signal
    return {
        "signal_id": stored.signal_id,
        "tenant_id": stored.tenant_id,
        "traversal_id": stored.traversal_id,
        "dedupe_key": signal.dedupe_key,
        "kind": signal.kind.value,
        "source": signal.source,
        "correlation_key": signal.correlation_key,
        "payload": {key: encode_value(value) for key, value in signal.payload.items()},
        "received_at": stored.received_at,
        "consumed_at": stored.consumed_at,
        "consumed_visit_seq": stored.consumed_visit_seq,
    }


def signal_from_row(row: RowMapping) -> StoredSignal:
    payload: dict[str, Value] = {}
    for key, raw in row["payload"].items():
        value = decode_value(raw)
        if isinstance(value, Unknown):
            raise ValueDecodeError(f"signal payload {key!r} cannot be UNKNOWN")
        payload[key] = value
    return StoredSignal(
        signal_id=row["signal_id"],
        tenant_id=row["tenant_id"],
        traversal_id=row["traversal_id"],
        signal=Signal(
            kind=SignalKind(row["kind"]),
            dedupe_key=row["dedupe_key"],
            source=row["source"],
            payload=payload,
            correlation_key=row["correlation_key"],
        ),
        received_at=row["received_at"],
        consumed_at=row["consumed_at"],
        consumed_visit_seq=row["consumed_visit_seq"],
    )
