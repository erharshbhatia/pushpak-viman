"""`node_visit` rows ↔ `NodeVisit`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.visit import NodeVisit, VisitStatus


def visit_to_row(visit: NodeVisit) -> dict[str, Any]:
    return {
        "traversal_id": visit.traversal_id,
        "visit_seq": visit.visit_seq,
        "tenant_id": visit.tenant_id,
        "frame_depth": visit.frame_depth,
        "graph_id": visit.graph_id,
        "graph_version": visit.graph_version,
        "node_id": visit.node_id,
        "node_type": visit.node_type,
        "status": visit.status.value,
        "edge_label": visit.edge_label,
        "to_node_id": visit.to_node_id,
        "result": dict(visit.result),
        "started_at": visit.started_at,
        "ended_at": visit.ended_at,
    }


def visit_from_row(row: RowMapping) -> NodeVisit:
    return NodeVisit(
        traversal_id=row["traversal_id"],
        visit_seq=row["visit_seq"],
        tenant_id=row["tenant_id"],
        frame_depth=row["frame_depth"],
        graph_id=row["graph_id"],
        graph_version=row["graph_version"],
        node_id=row["node_id"],
        node_type=row["node_type"],
        status=VisitStatus(row["status"]),
        edge_label=row["edge_label"],
        to_node_id=row["to_node_id"],
        result=row["result"],
        started_at=row["started_at"],
        ended_at=row["ended_at"],
    )
