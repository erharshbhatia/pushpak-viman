"""An objective's status follows its runs."""

import pytest

from engine.domain.case import ACTIVE_CASE_STATUSES, CaseStatus
from engine.domain.objective import objective_status
from engine.domain.traversal import TraversalStatus as T

C = CaseStatus


@pytest.mark.parametrize(
    ("live", "last_ended", "expected"),
    [
        (None, None, C.OPEN),
        (T.RUNNING, None, C.OPEN),
        (T.RUNNING, T.COMPLETED, C.OPEN),
        (T.AWAITING_INPUT, None, C.WAITING),
        (T.WAITING_EVENT, T.FAILED, C.WAITING),
        (T.WAITING_TIMER, None, C.WAITING),
        (T.WAITING_HUMAN, None, C.WAITING),
        (None, T.COMPLETED, C.RESOLVED),
        (None, T.FAILED, C.OPEN),
        (None, T.CANCELLED, C.CLOSED),
    ],
)
def test_objective_status_truth_table(live: T | None, last_ended: T | None, expected: C) -> None:
    assert objective_status(live=live, last_ended=last_ended) is expected


def test_open_means_open_or_waiting() -> None:
    assert {C.OPEN, C.WAITING} == ACTIVE_CASE_STATUSES
