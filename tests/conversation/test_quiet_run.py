"""A run is quiet while it only walked to its first question (pure)."""

from datetime import timedelta
from typing import Any
from uuid import UUID

from engine.conversation.quiet_run import quiet
from engine.domain.visit import NodeVisit, VisitStatus
from tests.persistence.contracts.builders import AT


def visit(
    seq: int,
    node_type: str,
    status: VisitStatus = VisitStatus.COMPLETED,
    result: dict[str, Any] | None = None,
) -> NodeVisit:
    at = AT + timedelta(seconds=seq)
    return NodeVisit(
        traversal_id=UUID(int=1),
        visit_seq=seq,
        tenant_id="t",
        frame_depth=0,
        graph_id="g",
        graph_version=1,
        node_id=f"n{seq}",
        node_type=node_type,
        status=status,
        edge_label=None,
        to_node_id=None,
        result=result or {},
        started_at=at,
        ended_at=at,
    )


ASKED = visit(9, "COLLECT", VisitStatus.YIELDED, {"question": {"text": "?"}})


def test_walking_to_the_first_question_is_quiet() -> None:
    assert quiet([visit(1, "SET"), visit(2, "FETCH"), visit(3, "BRANCH"), ASKED])


def test_a_message_a_write_a_handoff_an_earlier_question_or_a_wait_is_not() -> None:
    assert not quiet([visit(1, "INFORM", result={"messages": [{"text": "hi"}]}), ASKED])
    assert not quiet([visit(1, "ACT"), ASKED])
    assert not quiet([visit(1, "HANDOFF"), ASKED])
    assert not quiet([visit(1, "CHOOSE", VisitStatus.YIELDED, {"question": {}}), ASKED])
    assert not quiet([visit(1, "WAIT", VisitStatus.WAITING), ASKED])
    assert not quiet([visit(1, "FETCH", VisitStatus.FAILED), ASKED])
    used = {"audit": {"prefilled": {"mode": "skip", "outcome": "skipped"}}}
    assert not quiet([visit(1, "COLLECT", result=used), ASKED])


def test_a_run_not_at_a_question_is_not_quiet() -> None:
    assert not quiet([])
    assert not quiet([visit(1, "SET"), visit(2, "WAIT", VisitStatus.WAITING)])
