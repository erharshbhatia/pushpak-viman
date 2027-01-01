"""`graph_draft` rows ↔ `GraphDraft`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.graph_record import GraphDraft, GraphKindName
from engine.persistence.postgres.mappers.graph import object_or_none, scenarios_from_json


def draft_to_row(draft: GraphDraft) -> dict[str, Any]:
    return {
        "tenant_id": draft.tenant_id,
        "graph_id": draft.graph_id,
        "revision": draft.revision,
        "created_at": draft.created_at,
        "created_by": draft.created_by,
        **draft_content(draft),
    }


def draft_content(draft: GraphDraft) -> dict[str, Any]:
    """The columns a save rewrites (everything but identity, revision, and creation)."""
    return {
        "kind": draft.kind.value,
        "base_version": draft.base_version,
        "spec": dict(draft.spec),
        "layout": object_or_none(draft.layout),
        "scenarios": list(draft.scenarios),
        "updated_at": draft.updated_at,
        "updated_by": draft.updated_by,
    }


def draft_from_row(row: RowMapping) -> GraphDraft:
    return GraphDraft(
        tenant_id=row["tenant_id"],
        graph_id=row["graph_id"],
        kind=GraphKindName(row["kind"]),
        base_version=row["base_version"],
        revision=row["revision"],
        spec=row["spec"],
        layout=row["layout"],
        scenarios=scenarios_from_json(row["scenarios"]),
        created_at=row["created_at"],
        created_by=row["created_by"],
        updated_at=row["updated_at"],
        updated_by=row["updated_by"],
    )
