"""`graph_event` rows ↔ `GraphEvent`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.graph_event import GraphEvent, GraphEventKind


def event_to_row(event: GraphEvent) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "tenant_id": event.tenant_id,
        "graph_id": event.graph_id,
        "version": event.version,
        "kind": event.kind.value,
        "actor": event.actor,
        "at": event.at,
        "details": dict(event.details),
    }


def event_from_row(row: RowMapping) -> GraphEvent:
    return GraphEvent(
        event_id=row["event_id"],
        tenant_id=row["tenant_id"],
        graph_id=row["graph_id"],
        version=row["version"],
        kind=GraphEventKind(row["kind"]),
        actor=row["actor"],
        at=row["at"],
        details=row["details"],
    )
