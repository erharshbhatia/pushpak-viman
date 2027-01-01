"""`counter` rows ↔ `Counter`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.counter import Counter


def counter_to_row(counter: Counter) -> dict[str, Any]:
    return {
        "tenant_id": counter.tenant_id,
        "namespace": counter.namespace,
        "subject_key": counter.subject_key,
        "count": counter.count,
        "window_started_at": counter.window_started_at,
        "last_event_at": counter.last_event_at,
        "last_event_ref": counter.last_event_ref,
        "version": counter.version,
        "updated_at": counter.updated_at,
    }


def counter_from_row(row: RowMapping) -> Counter:
    return Counter(
        tenant_id=row["tenant_id"],
        namespace=row["namespace"],
        subject_key=row["subject_key"],
        count=row["count"],
        window_started_at=row["window_started_at"],
        last_event_at=row["last_event_at"],
        last_event_ref=row["last_event_ref"],
        version=row["version"],
        updated_at=row["updated_at"],
    )
