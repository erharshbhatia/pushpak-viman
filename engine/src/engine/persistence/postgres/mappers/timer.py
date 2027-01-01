"""`traversal_timer` rows ↔ `Timer`."""

from typing import Any

from sqlalchemy import RowMapping

from engine.domain.timer import Timer, TimerPurpose


def timer_to_row(timer: Timer) -> dict[str, Any]:
    return {
        "timer_id": timer.timer_id,
        "tenant_id": timer.tenant_id,
        "traversal_id": timer.traversal_id,
        "node_id": timer.node_id,
        "purpose": timer.purpose.value,
        "due_at": timer.due_at,
        "fired_at": timer.fired_at,
        "cancelled_at": timer.cancelled_at,
    }


def timer_from_row(row: RowMapping) -> Timer:
    return Timer(
        timer_id=row["timer_id"],
        tenant_id=row["tenant_id"],
        traversal_id=row["traversal_id"],
        node_id=row["node_id"],
        purpose=TimerPurpose(row["purpose"]),
        due_at=row["due_at"],
        fired_at=row["fired_at"],
        cancelled_at=row["cancelled_at"],
    )
