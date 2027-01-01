"""`turn_result` rows ↔ `TurnResult` (the outcome is stored whole as JSON)."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.outcome import OUTCOME_ADAPTER, TurnResult


def turn_result_to_row(result: TurnResult) -> dict[str, Any]:
    return {
        "traversal_id": result.traversal_id,
        "turn_id": result.turn_id,
        "tenant_id": result.tenant_id,
        "outcome": OUTCOME_ADAPTER.dump_python(result.outcome, mode="json"),
        "recorded_at": result.recorded_at,
    }


def turn_result_from_row(row: RowMapping) -> TurnResult:
    return TurnResult(
        traversal_id=row["traversal_id"],
        turn_id=row["turn_id"],
        tenant_id=row["tenant_id"],
        outcome=OUTCOME_ADAPTER.validate_python(row["outcome"]),
        recorded_at=row["recorded_at"],
    )
