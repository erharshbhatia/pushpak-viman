"""`tool_call` records → evidence tool outcomes.

Only a `CONFIRMED` outcome supports a completed-state claim; reads are `CONFIRMED` evidence of
what the provider returned.
"""

from collections.abc import Iterable

from engine.domain.tool_call import ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.values import decode_value
from engine.expr.unknown import Unknown
from engine.response.evidence import ToolOutcome, ToolOutcomeStatus

UNRESOLVED = frozenset({ToolCallStatus.PENDING, ToolCallStatus.UNKNOWN})


def tool_outcomes(records: Iterable[ToolCallRecord]) -> tuple[ToolOutcome, ...]:
    outcomes = []
    for record in records:
        result = decode_value(record.result) if record.result is not None else None
        outcomes.append(
            ToolOutcome(
                operation=record.operation,
                status=ToolOutcomeStatus(record.status.value),
                tool_call_id=record.tool_call_id,
                result=None if isinstance(result, Unknown) else result,
            )
        )
    return tuple(outcomes)


def has_unresolved_write(records: Iterable[ToolCallRecord]) -> bool:
    """A write whose outcome is not settled yet (the ACT protocol is still on it)."""
    return any(r.op_class is not ToolOpClass.READ and r.status in UNRESOLVED for r in records)
