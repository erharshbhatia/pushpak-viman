"""`traversal` rows ↔ `Traversal` (frame stack and pause state via `frame_state`)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.case import CaseId
from engine.domain.traversal import Traversal, TraversalId, TraversalStatus
from engine.domain.turn import TurnId
from engine.persistence.postgres.mappers.frame_state import (
    frames_from_json,
    prompt_from_json,
    state_to_json,
    turn_from_json,
    wait_from_json,
)
from engine.persistence.postgres.mappers.json_fields import integer, obj, opt_uuid


def traversal_to_row(traversal: Traversal) -> dict[str, Any]:
    return {
        "traversal_id": traversal.id,
        "tenant_id": traversal.tenant_id,
        "case_id": traversal.case_id,
        "origin_conversation_id": traversal.origin_conversation_id,
        "graph_id": traversal.graph_id,
        "graph_version": traversal.graph_version,
        **mutable_columns(traversal),
        "version": traversal.version,
        "lease_owner": traversal.lease_owner,
        "lease_expires_at": traversal.lease_expires_at,
        "created_at": traversal.created_at,
        "wake_failures": traversal.wake_failures,
    }


def mutable_columns(traversal: Traversal) -> dict[str, Any]:
    """The columns a checkpoint rewrites (everything but identity, version, and lease)."""
    return {
        "status": traversal.status.value,
        "frame_stack": state_to_json(traversal),
        "outcome": traversal.outcome,
        "updated_at": traversal.updated_at,
        "completed_at": traversal.completed_at,
    }


def traversal_from_row(row: RowMapping) -> Traversal:
    doc = obj(row["frame_stack"], "frame_stack")
    last_input_turn_id = opt_uuid(doc.get("last_input_turn_id"), "last_input_turn_id")
    return Traversal(
        id=TraversalId(row["traversal_id"]),
        tenant_id=row["tenant_id"],
        case_id=CaseId(row["case_id"]),
        graph_id=row["graph_id"],
        graph_version=row["graph_version"],
        status=TraversalStatus(row["status"]),
        frames=frames_from_json(doc),
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        origin_conversation_id=row["origin_conversation_id"],
        outcome=row["outcome"],
        lease_owner=row["lease_owner"],
        lease_expires_at=row["lease_expires_at"],
        completed_at=row["completed_at"],
        wait=wait_from_json(doc),
        prompt=prompt_from_json(doc),
        active_turn=turn_from_json(doc),
        last_input_turn_id=None if last_input_turn_id is None else TurnId(last_input_turn_id),
        last_visit_seq=integer(doc.get("last_visit_seq", 0), "last_visit_seq"),
        wake_failures=row["wake_failures"],
    )
