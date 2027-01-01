"""What each visit received and produced, rebuilt from the stored visit log."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from engine.application.visit_values import (
    MAX_INPUT_CHARS,
    MAX_VALUE_CHARS,
    shown,
    shown_mapping,
    visit_values,
)
from engine.domain.case import CaseId
from engine.domain.facts import Fact, FactSource, Provenance
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.domain.values import JsonValue, encode_value
from engine.domain.visit import NodeVisit, VisitStatus
from engine.expr.unknown import UNKNOWN, Value
from engine.runtime.frames import apply_writes, encode_writes

NOW = datetime(2026, 11, 22, tzinfo=UTC)
TRAVERSAL = TraversalId(UUID(int=1))
SEEN = Provenance(source=FactSource.ENTERPRISE, observed_at=NOW)


def visit(
    seq: int,
    result: dict[str, JsonValue],
    *,
    depth: int = 0,
    status: VisitStatus = VisitStatus.COMPLETED,
) -> NodeVisit:
    return NodeVisit(
        traversal_id=TRAVERSAL,
        visit_seq=seq,
        tenant_id="t",
        frame_depth=depth,
        graph_id="g",
        graph_version=1,
        node_id=f"n{seq}",
        node_type="SET",
        status=status,
        edge_label="next",
        to_node_id=None,
        result=result,
        started_at=NOW,
        ended_at=NOW,
    )


def writes(**slots: JsonValue) -> dict[str, JsonValue]:
    return {"writes": {f"ctx.{slot}": value for slot, value in slots.items()}}


def traversal(ctx: dict[str, Value]) -> Traversal:
    facts = {slot: Fact(value, SEEN) for slot, value in ctx.items()}
    return Traversal(
        id=TRAVERSAL,
        tenant_id="t",
        case_id=CaseId(UUID(int=2)),
        graph_id="g",
        graph_version=1,
        status=TraversalStatus.AWAITING_INPUT,
        frames=(Frame(graph_id="g", graph_version=1, cursor="n1", ctx=facts),),
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )


def test_the_input_is_the_ctx_before_the_visit() -> None:
    values = visit_values(
        [
            visit(3, {}),
            visit(1, writes(amount=1240)),
            visit(2, {**writes(**{"customer.name": "A"}), "output": {"ok": True}}),
        ]
    )
    assert values[1].input == {}
    assert values[2].input == {"amount": 1240}
    assert values[2].writes == {"ctx.customer.name": "A"}
    assert values[2].output == {"ok": True}
    assert values[3].input == {"amount": 1240, "customer": {"name": "A"}}


def test_a_subgraph_frame_has_its_own_ctx_each_time_it_is_entered() -> None:
    values = visit_values(
        [
            visit(1, writes(x=1)),
            visit(2, {"entered": "s@1"}),
            visit(3, writes(y=2), depth=1),
            visit(4, {"outcome": "OK", "output": {}}, depth=1),
            visit(5, writes(z=3)),
            visit(6, {"entered": "s@1"}),
            visit(7, {}, depth=1),
        ]
    )
    assert values[3].input == {}
    assert values[4].input == {"y": 2}
    assert values[5].input == {"x": 1}
    assert values[7].input == {}


def test_the_root_starts_with_the_slots_no_visit_wrote() -> None:
    held = traversal({"given": "A1", "amount": Decimal("12.50")})
    values = visit_values([visit(1, writes(amount=5)), visit(2, {})], held)
    assert values[1].input == {"given": "A1"}
    assert values[2].input == {"given": "A1", "amount": 5}


@pytest.mark.parametrize("status", [VisitStatus.YIELDED, VisitStatus.WAITING, VisitStatus.FAILED])
def test_a_visit_that_did_not_complete_changes_no_ctx(status: VisitStatus) -> None:
    values = visit_values([visit(1, writes(x=1), status=status), visit(2, {})])
    assert values[2].input == {}


@pytest.mark.parametrize(
    "facts",
    [
        {"ctx.a": Fact(1, SEEN)},
        {"ctx.a.b": Fact(2, SEEN)},
        {"ctx.a.b.c": Fact("deep", SEEN)},
        {"ctx.a": None},
        {"ctx.a.b": None},
        {"ctx.missing.b": None},
        {"ctx.scalar.b": Fact(3, SEEN)},
    ],
)
def test_a_write_is_applied_as_the_runtime_applies_it(facts: dict[str, Fact | None]) -> None:
    before: dict[str, Fact] = {
        "a": Fact({"b": 1, "keep": True}, SEEN),
        "scalar": Fact(7, SEEN),
    }
    first: dict[str, Fact | None] = {f"ctx.{slot}": fact for slot, fact in before.items()}
    values = visit_values(
        [
            visit(1, {"writes": encode_writes(first)}),
            visit(2, {"writes": encode_writes(facts)}),
            visit(3, {}),
        ]
    )
    after = apply_writes(before, facts)
    assert values[3].input == {slot: encode_value(fact.value) for slot, fact in after.items()}


def test_tagged_values_read_as_plain_ones() -> None:
    assert shown(encode_value(Decimal("12.50"))) == "12.50"
    assert shown(encode_value(NOW)) == NOW.isoformat()
    assert shown(encode_value(UNKNOWN)) == "UNKNOWN"
    assert shown(encode_value({"$t": "data", "n": [Decimal("1.0")]})) == {
        "$t": "data",
        "n": ["1.0"],
    }


def test_large_values_are_cut_and_a_large_input_names_every_slot() -> None:
    cut = shown("x" * (MAX_VALUE_CHARS + 1))
    assert isinstance(cut, dict)
    assert cut["cut"] is True
    assert shown_mapping({"a": "short"}) == {"a": "short"}

    each = "y" * (MAX_VALUE_CHARS - 2)
    slots = {f"s{i}": each for i in range(MAX_INPUT_CHARS // MAX_VALUE_CHARS + 2)}
    values = visit_values([visit(1, writes(**slots)), visit(2, {})])
    assert set(values[2].input) == set(slots)
    assert values[2].input["s0"] == each
    assert values[2].input[list(slots)[-1]] != each
