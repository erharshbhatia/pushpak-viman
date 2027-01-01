"""Which visits an expiry caused, and so don't count as active time."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from engine.application.traversal_activity import active_until
from engine.domain.values import JsonValue
from engine.domain.visit import NodeVisit, VisitStatus

AT = datetime(2026, 12, 28, 10, 0, tzinfo=UTC)


def _visit(
    minute: int,
    node_type: str,
    status: VisitStatus = VisitStatus.COMPLETED,
    *,
    edge: str | None = "next",
    result: dict[str, JsonValue] | None = None,
) -> NodeVisit:
    at = _minute(minute)
    return NodeVisit(
        traversal_id=UUID(int=1),
        visit_seq=minute,
        tenant_id="t1",
        frame_depth=0,
        graph_id="toy",
        graph_version=1,
        node_id="node",
        node_type=node_type,
        status=status,
        edge_label=edge,
        to_node_id=None,
        result=result or {},
        started_at=at,
        ended_at=at,
    )


def _minute(minute: int) -> datetime:
    return AT + timedelta(minutes=minute)


def _asked(minute: int) -> NodeVisit:
    return _visit(minute, "COLLECT", VisitStatus.YIELDED, edge=None)


def test_a_traversal_without_visits_has_no_active_time() -> None:
    assert active_until([]) is None


def test_a_question_an_expiry_led_to_does_not_count_but_its_answer_does() -> None:
    asked_again = [_asked(0), _visit(5, "COLLECT", edge="timeout"), _asked(6)]
    assert active_until(asked_again) == _minute(0)
    assert active_until([*asked_again, _visit(7, "COLLECT")]) == _minute(7)


def test_a_person_who_did_not_answer_in_time_does_not_count() -> None:
    waited = [
        _visit(0, "HANDOFF", VisitStatus.WAITING, edge=None),
        _visit(30, "HANDOFF", edge="sla_breach"),
        _visit(31, "COMPLETE", edge=None),
    ]
    assert active_until(waited) == _minute(0)


def test_a_question_that_expired_with_nowhere_to_go_does_not_count() -> None:
    expired = _visit(
        60, "COLLECT", VisitStatus.FAILED, edge=None, result={"reason": "PROMPT_EXPIRED"}
    )
    assert active_until([_asked(0), expired]) == _minute(0)


def test_a_slow_tool_call_and_a_planned_delay_count() -> None:
    assert active_until([_visit(0, "SET"), _visit(1, "FETCH", edge="timeout")]) == _minute(1)
    paused = [_visit(0, "WAIT_TIMER", VisitStatus.WAITING, edge=None), _visit(3, "WAIT_TIMER")]
    assert active_until(paused) == _minute(3)
