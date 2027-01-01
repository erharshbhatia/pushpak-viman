"""`traversal_wait` rows ↔ `TraversalWait`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.wait import TraversalWait, WaitKind


def wait_to_row(wait: TraversalWait) -> dict[str, Any]:
    return {
        "traversal_id": wait.traversal_id,
        "tenant_id": wait.tenant_id,
        "node_id": wait.node_id,
        "kind": wait.kind.value,
        "event_source": wait.event_source,
        "event_key": wait.event_key,
        "hint_sources": list(wait.hint_sources),
        "opened_at": wait.opened_at,
        "deadline_at": wait.deadline_at,
    }


def wait_from_row(row: RowMapping) -> TraversalWait:
    return TraversalWait(
        traversal_id=row["traversal_id"],
        tenant_id=row["tenant_id"],
        node_id=row["node_id"],
        kind=WaitKind(row["kind"]),
        event_source=row["event_source"],
        event_key=row["event_key"],
        hint_sources=tuple(row["hint_sources"]),
        opened_at=row["opened_at"],
        deadline_at=row["deadline_at"],
    )
