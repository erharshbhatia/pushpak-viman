"""An objective's status, derived from its runs. Pure.

Lives beside `case.py` rather than in it because `traversal.py` imports `CaseId` from there.
"""

from engine.domain.case import CaseStatus
from engine.domain.traversal import TraversalStatus


def objective_status(
    *, live: TraversalStatus | None, last_ended: TraversalStatus | None
) -> CaseStatus:
    """The status an objective has given its live run (at most one) and its newest ended run.

    A live run waiting on anything (a question, an event, a timer, a person) → `WAITING`; a
    live run walking, no run yet, or a last run that `FAILED` (it can be retried) → `OPEN`;
    a last run `COMPLETED` → `RESOLVED`; `CANCELLED` → `CLOSED`.
    """
    if live is not None:
        return CaseStatus.OPEN if live is TraversalStatus.RUNNING else CaseStatus.WAITING
    match last_ended:
        case TraversalStatus.COMPLETED:
            return CaseStatus.RESOLVED
        case TraversalStatus.CANCELLED:
            return CaseStatus.CLOSED
        case _:
            return CaseStatus.OPEN
