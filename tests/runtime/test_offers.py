"""`offered_facts`: a completed run's offers, read from its root frame."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from engine.domain.case import CaseId
from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.runtime.offers import OfferWithheld, offered_facts
from tests.graph_fixtures import load_registry
from tests.runtime.harness import CARRIED
from tests.runtime.vocabulary import install_test_vocabulary

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
RUN = TraversalId(UUID(int=7))
TOOL_CALL = UUID(int=9)


@pytest.fixture(scope="module")
def graph() -> CompiledGraph:
    registry = load_registry(CARRIED, extension_hooks=[install_test_vocabulary])
    return registry.require(GraphRef("carried", 1))


def _fact(
    value: str,
    source: FactSource,
    *,
    age: timedelta = timedelta(0),
    max_age: timedelta | None = None,
    realtime: bool = False,
    tool_call_id: UUID | None = None,
) -> Fact:
    provenance = Provenance(
        source=source,
        observed_at=NOW - age,
        max_age=max_age,
        realtime=realtime,
        tool_call_id=tool_call_id,
    )
    return Fact(value, provenance)


def _run(ctx: dict[str, Fact], status: TraversalStatus = TraversalStatus.COMPLETED) -> Traversal:
    root = Frame(graph_id="carried", graph_version=1, cursor="end", ctx=ctx)
    return Traversal(
        id=RUN,
        tenant_id="t",
        case_id=CaseId(UUID(int=3)),
        graph_id="carried",
        graph_version=1,
        status=status,
        frames=(root,),
        version=3,
        created_at=NOW,
        updated_at=NOW,
        completed_at=NOW,
    )


def test_a_customer_value_is_offered_with_its_own_provenance_marked_as_an_offer(
    graph: CompiledGraph,
) -> None:
    stored = _fact("C-1", FactSource.CUSTOMER, max_age=timedelta(hours=1), tool_call_id=TOOL_CALL)

    offered = offered_facts(graph, _run({"customer_ref": stored}), now=NOW)

    assert offered.facts == {
        "customer_ref": Fact(
            "C-1",
            replace(stored.provenance, carried=Carried(origin=CarriedFrom.OFFER, ref=str(RUN))),
        )
    }
    assert offered.withheld == {}


@pytest.mark.parametrize(
    "status", [TraversalStatus.FAILED, TraversalStatus.CANCELLED, TraversalStatus.AWAITING_INPUT]
)
def test_only_a_completed_run_offers(graph: CompiledGraph, status: TraversalStatus) -> None:
    run = _run({"customer_ref": _fact("C-1", FactSource.CUSTOMER)}, status)

    assert offered_facts(graph, run, now=NOW).facts == {}


def test_enterprise_realtime_and_stale_facts_are_withheld(graph: CompiledGraph) -> None:
    run = _run({"account": _fact("A-1", FactSource.ENTERPRISE)})
    stale = _run(
        {
            "customer_ref": _fact(
                "C", FactSource.CUSTOMER, age=timedelta(hours=2), max_age=timedelta(hours=1)
            )
        }
    )
    realtime = _run({"customer_ref": _fact("C", FactSource.CUSTOMER, realtime=True)})

    assert offered_facts(graph, run, now=NOW).withheld == {"account_id": OfferWithheld.ENTERPRISE}
    assert offered_facts(graph, run, now=NOW).facts == {}
    assert offered_facts(graph, stale, now=NOW).withheld == {"customer_ref": OfferWithheld.STALE}
    assert offered_facts(graph, realtime, now=NOW).withheld == {
        "customer_ref": OfferWithheld.REALTIME
    }


def test_a_run_of_another_graph_version_offers_nothing(graph: CompiledGraph) -> None:
    run = _run({"customer_ref": _fact("C-1", FactSource.CUSTOMER)})
    other = replace(run, frames=(replace(run.frames[0], graph_version=2),))

    assert offered_facts(graph, other, now=NOW).facts == {}


def test_a_slot_never_set_is_simply_absent(graph: CompiledGraph) -> None:
    offered = offered_facts(graph, _run({}), now=NOW)

    assert (offered.facts, offered.withheld) == ({}, {})
