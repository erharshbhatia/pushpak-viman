"""Frame paths, resume edges, and ctx JSON: pure helpers of the harness probe."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from engine.domain.facts import Fact, FactSource, Provenance
from engine.domain.traversal import Frame
from engine.domain.visit import NodeVisit, VisitStatus
from engine.expr.unknown import UNKNOWN, Value
from simulator.harness.probe import _last_branch_write
from simulator.harness.values import read_path, to_json
from simulator.harness.visits import cursor_path, resume_edge, visit_paths
from simulator.probe import MISSING

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
TRAVERSAL = UUID(int=1)


def _visit(
    seq: int,
    node: str,
    *,
    depth: int = 0,
    graph: str = "restart_instance",
    status: VisitStatus = VisitStatus.COMPLETED,
    edge: str | None = "next",
) -> NodeVisit:
    return NodeVisit(
        traversal_id=TRAVERSAL,
        visit_seq=seq,
        tenant_id="t",
        frame_depth=depth,
        graph_id=graph,
        graph_version=1,
        node_id=node,
        node_type="X",
        status=status,
        edge_label=edge,
        to_node_id=None,
        result={},
        started_at=AT,
        ended_at=AT,
    )


def _frame(graph: str, cursor: str, **ctx: Value) -> Frame:
    provenance = Provenance(source=FactSource.ENTERPRISE, observed_at=AT)
    facts = {slot: Fact(value, provenance) for slot, value in ctx.items()}
    return Frame(graph_id=graph, graph_version=1, cursor=cursor, ctx=facts)


def test_branch_evidence_prefers_a_nested_overwrite_to_an_old_parent_value() -> None:
    field = "ctx.account.usage.amount"
    visits = [
        replace(
            _visit(1, "load"),
            result={"writes": {"ctx.account": {"usage": {"amount": 12}}}},
        ),
        replace(_visit(2, "adjust"), result={"writes": {field: 42}}),
        replace(_visit(3, "irrelevant", depth=1), result={"writes": {field: 99}}),
    ]
    assert _last_branch_write(visits, 0, field) == 42
    visits.append(replace(_visit(4, "clear"), result={"writes": {"ctx.account.usage": None}}))
    assert _last_branch_write(visits, 0, field) is MISSING


def test_cursor_path_names_the_frames_below_the_root() -> None:
    root = _frame("diagnose", "investigate_heat")
    spike = _frame("heat_checks", "feedback")
    check = _frame("collect_feedback", "ask_resolved")

    assert cursor_path([root]) == "investigate_heat"
    assert cursor_path([root, spike, check]) == "heat_checks/collect_feedback/ask_resolved"


def test_visit_paths_rebuild_the_frame_stack_three_levels_deep() -> None:
    visits = [
        _visit(1, "identify"),
        _visit(2, "lookup", depth=1, graph="identify_account"),
        _visit(3, "identify"),
        _visit(4, "investigate_heat"),
        _visit(5, "read_context", depth=1, graph="heat_checks"),
        _visit(6, "ask_resolved", depth=2, graph="collect_feedback"),
        _visit(7, "close", depth=1, graph="heat_checks"),
        _visit(8, "close_explained"),
    ]

    assert visit_paths(visits) == [
        "identify",
        "identify_account/lookup",
        "identify",
        "investigate_heat",
        "heat_checks/read_context",
        "heat_checks/collect_feedback/ask_resolved",
        "heat_checks/close",
        "close_explained",
    ]


def test_resume_edge_is_the_edge_out_of_the_last_pause() -> None:
    waiting = VisitStatus.WAITING
    visits = [
        _visit(1, "ask_location", status=VisitStatus.YIELDED, edge=None),
        _visit(2, "ask_location", edge="timeout"),
        _visit(3, "no_location"),
        _visit(4, "open_ticket", edge="confirmed"),
        _visit(5, "handoff_with_ticket", status=waiting, edge=None),
    ]
    assert resume_edge(visits) == "timeout"

    hinted = [
        _visit(1, "await_restart", status=waiting, edge=None),
        _visit(2, "await_restart", edge="hint.status_hint"),
        _visit(3, "hint_status_check", edge="PENDING"),
        _visit(4, "await_restart", status=waiting, edge=None),
    ]
    assert resume_edge(hinted) == "hint.status_hint"
    assert resume_edge(hinted[:1]) is None


def test_to_json_uses_the_tests_yaml_forms() -> None:
    value: Value = {
        "amount": Decimal("7400.00"),
        "at": AT,
        "ttl": timedelta(minutes=15),
        "items": [1, UNKNOWN],
    }

    assert to_json(value) == {
        "amount": "7400.00",
        "at": "2026-09-27T09:30:00+00:00",
        "ttl": 900.0,
        "items": [1, None],
    }
    assert to_json(UNKNOWN) is MISSING


def test_read_path_searches_the_top_frame_then_down_to_the_root() -> None:
    root = _frame("restart_instance", "identify", account={"account_id": "1"}, lock={"count": 2})
    sub = _frame(
        "identify_account",
        "confirm_one",
        account={"account_id": "2"},
        accounts=[{"account_id": "9"}],
    )
    frames = [sub.ctx, root.ctx]

    assert read_path(frames, "account.account_id") == "2"
    assert read_path(frames, "lock.count") == 2
    assert read_path(frames, "accounts.0.account_id") == "9"
    assert read_path(frames, "lock.missing") is MISSING
    assert read_path(frames, "nothing") is MISSING
