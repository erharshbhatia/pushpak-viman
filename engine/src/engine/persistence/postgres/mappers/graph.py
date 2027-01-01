"""`graph` rows ↔ `PublishedGraph` (plus the JSON helpers the other graph mappers share)."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import RowMapping

from engine.domain.graph_record import GraphKindName, GraphStatus, PublishedGraph
from engine.domain.values import JsonValue
from engine.persistence.postgres.mappers.json_fields import arr


def graph_to_row(graph: PublishedGraph) -> dict[str, Any]:
    return {
        "tenant_id": graph.tenant_id,
        "graph_id": graph.graph_id,
        "version": graph.version,
        "kind": graph.kind.value,
        "status": graph.status.value,
        "checksum": graph.checksum,
        "spec": dict(graph.spec),
        "published_at": graph.published_at,
        "published_by": graph.published_by,
        "layout": object_or_none(graph.layout),
        "scenarios": list(graph.scenarios),
        "retired_at": graph.retired_at,
        "retired_by": graph.retired_by,
        "note": graph.note,
    }


def graph_from_row(row: RowMapping) -> PublishedGraph:
    return PublishedGraph(
        tenant_id=row["tenant_id"],
        graph_id=row["graph_id"],
        version=row["version"],
        kind=GraphKindName(row["kind"]),
        status=GraphStatus(row["status"]),
        checksum=row["checksum"],
        spec=row["spec"],
        published_at=row["published_at"],
        published_by=row["published_by"],
        layout=row["layout"],
        scenarios=scenarios_from_json(row["scenarios"]),
        retired_at=row["retired_at"],
        retired_by=row["retired_by"],
        note=row["note"],
    )


def object_or_none(value: Mapping[str, JsonValue] | None) -> dict[str, JsonValue] | None:
    return None if value is None else dict(value)


def scenarios_from_json(data: JsonValue) -> tuple[JsonValue, ...]:
    return tuple(arr(data, "scenarios"))
