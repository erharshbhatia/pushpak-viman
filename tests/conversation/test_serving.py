"""What an open run is serving, as the reading sees it: short customer or
enterprise values by slot name, personal ones masked, never a computed value."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

import pytest

from engine.conversation.serving import HIDDEN, MAX_SERVING, serving, shown_value
from engine.domain.case import CaseId
from engine.domain.facts import Fact, FactSource, Provenance
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.expr.unknown import Value
from engine.graph.spec.context import ContextSlotSpec

NOW = datetime(2026, 12, 23, tzinfo=UTC)
SEEN = Provenance(source=FactSource.ENTERPRISE, observed_at=NOW)


def slot(source: FactSource, *, pii: bool = False) -> ContextSlotSpec:
    return ContextSlotSpec(type="string", source=source, pii=pii)


class Graphs:
    """A registry stub: `get(ref)` gives a graph whose spec declares `context`."""

    def __init__(self, **graphs: dict[str, ContextSlotSpec]) -> None:
        self._graphs = {
            ref.replace("_at_", "@"): SimpleNamespace(spec=SimpleNamespace(context=context))
            for ref, context in graphs.items()
        }

    def get(self, ref: str) -> object | None:
        return self._graphs.get(ref)


def frame(graph: str, **ctx: Value) -> Frame:
    return Frame(
        graph_id=graph,
        graph_version=1,
        cursor="n",
        ctx={name: Fact(value, SEEN) for name, value in ctx.items()},
    )


def run(*frames: Frame) -> Traversal:
    return Traversal(
        id=TraversalId(UUID(int=1)),
        tenant_id="t",
        case_id=CaseId(UUID(int=2)),
        graph_id=frames[0].graph_id,
        graph_version=1,
        status=TraversalStatus.AWAITING_INPUT,
        frames=frames,
        version=1,
        created_at=NOW,
        updated_at=NOW,
    )


ROOT = {
    "kind": slot(FactSource.CUSTOMER),
    "account": slot(FactSource.ENTERPRISE, pii=True),
    "asked": slot(FactSource.COMPUTED),
    "label": slot(FactSource.ENTERPRISE),
    "guess": slot(FactSource.MODEL),
}


def test_customer_and_enterprise_values_are_shown_and_personal_ones_masked() -> None:
    traversal = run(
        frame("g", kind="MONTHLY", account="11000001", asked="2", label="Oct 2026", guess="x")
    )
    assert serving(traversal, Graphs(g_at_1=ROOT)) == {  # type: ignore[arg-type]
        "kind": "MONTHLY",
        "account": "…0001",
        "label": "Oct 2026",
    }


def test_empty_long_and_non_text_values_are_left_out() -> None:
    traversal = run(
        frame(
            "g",
            kind=None,
            account=12345678,
            label="https://example.test/a/very/long/link/to/a/document.pdf",
        )
    )
    assert serving(traversal, Graphs(g_at_1=ROOT)) == {}  # type: ignore[arg-type]


def test_an_undeclared_slot_or_unknown_graph_shows_nothing() -> None:
    assert serving(run(frame("g", other="x")), Graphs(g_at_1=ROOT)) == {}  # type: ignore[arg-type]
    assert serving(run(frame("g", kind="MONTHLY")), Graphs()) == {}  # type: ignore[arg-type]


def test_the_root_frame_comes_first_and_a_deeper_frame_adds_its_own_names() -> None:
    sub = {"kind": slot(FactSource.CUSTOMER), "period": slot(FactSource.CUSTOMER)}
    traversal = run(frame("g", kind="MONTHLY"), frame("s", kind="OTHER", period="2026-10"))
    assert serving(traversal, Graphs(g_at_1=ROOT, s_at_1=sub)) == {  # type: ignore[arg-type]
        "kind": "MONTHLY",
        "period": "2026-10",
    }


def test_at_most_max_serving_values_are_shown() -> None:
    many = {f"v{i}": slot(FactSource.CUSTOMER) for i in range(MAX_SERVING + 3)}
    traversal = run(frame("g", **dict.fromkeys(many, "x")))
    assert len(serving(traversal, Graphs(g_at_1=many))) == MAX_SERVING  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("value", "pii", "shown"),
    [
        ("UPI", False, "UPI"),
        ("  2026-10 ", False, "2026-10"),
        ("11000001", True, "…0001"),
        ("5550000001", True, "…0001"),
        ("123456", True, HIDDEN),
        ("Test Customer A", True, HIDDEN),
        ("one two three four five", False, None),
        ("", False, None),
        (True, False, None),
        (5, False, None),
    ],
)
def test_shown_value(value: object, pii: bool, shown: str | None) -> None:
    assert shown_value(value, pii=pii) == shown
