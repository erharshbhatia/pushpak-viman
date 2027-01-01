"""`decision` rows ↔ `Decision`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.decision import Decision


def decision_to_row(decision: Decision) -> dict[str, Any]:
    return {
        "decision_id": decision.decision_id,
        "tenant_id": decision.tenant_id,
        "traversal_id": decision.traversal_id,
        "visit_seq": decision.visit_seq,
        "node_id": decision.node_id,
        "graph_id": decision.graph_id,
        "graph_version": decision.graph_version,
        "policy_id": decision.policy_id,
        "matched_rule": decision.matched_rule,
        "is_unknown": decision.is_unknown,
        "inputs": dict(decision.inputs),
        "outcome": dict(decision.outcome),
        "reason_codes": list(decision.reason_codes),
        "decided_at": decision.decided_at,
    }


def decision_from_row(row: RowMapping) -> Decision:
    return Decision(
        decision_id=row["decision_id"],
        tenant_id=row["tenant_id"],
        traversal_id=row["traversal_id"],
        visit_seq=row["visit_seq"],
        node_id=row["node_id"],
        graph_id=row["graph_id"],
        graph_version=row["graph_version"],
        policy_id=row["policy_id"],
        matched_rule=row["matched_rule"],
        is_unknown=row["is_unknown"],
        inputs=row["inputs"],
        outcome=row["outcome"],
        reason_codes=tuple(row["reason_codes"]),
        decided_at=row["decided_at"],
    )
