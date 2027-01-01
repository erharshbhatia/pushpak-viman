"""The `visit.checkpointed` log carries what a visit used from an earlier message
(masked labels from the visit audit), never the value."""

from datetime import UTC, datetime
from uuid import uuid4

from engine.domain.visit import NodeVisit, VisitStatus
from engine.runtime.durable.wake_loop import _placed_fields

AT = datetime(2026, 12, 23, tzinfo=UTC)


def visit(result: dict[str, object]) -> NodeVisit:
    return NodeVisit(
        traversal_id=uuid4(),
        visit_seq=1,
        tenant_id="t",
        frame_depth=0,
        graph_id="g",
        graph_version=1,
        node_id="n",
        node_type="CHOOSE",
        status=VisitStatus.COMPLETED,
        edge_label="next",
        to_node_id=None,
        result=result,  # type: ignore[arg-type]
        started_at=AT,
        ended_at=AT,
    )


def test_a_prefilled_visit_logs_the_audit_block_with_the_masked_label() -> None:
    prefilled = {
        "mode": "skip",
        "slot": "ref",
        "origin": "PLACEMENT",
        "outcome": "skipped",
        "ref": "g/n",
        "label": "••••5678",
    }
    fields = _placed_fields(visit({"audit": {"prefilled": prefilled}}))
    assert fields == {"prefilled": prefilled}


def test_a_set_visit_logs_its_placed_labels() -> None:
    fields = _placed_fields(
        visit({"audit": {"placed_values": ["ref"], "placed_labels": {"ref": "••••5678"}}})
    )
    assert fields == {"placed": {"ref": "••••5678"}}


def test_a_plain_visit_logs_nothing_extra() -> None:
    assert _placed_fields(visit({})) == {}
    assert _placed_fields(None) == {}
