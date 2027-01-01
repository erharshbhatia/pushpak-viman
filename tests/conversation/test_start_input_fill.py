"""Filling start inputs: precedence, the checks, the account gate,
offers, the vocabulary check, and the audit. Pure, plus one load through the memory store."""

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import cast
from uuid import UUID

import pytest

from engine.conversation.objectives import Objective, Objectives
from engine.conversation.start_input_fill import (
    FillRejection,
    FillResult,
    RelatedRun,
    StartSources,
    fill_start_inputs,
)
from engine.conversation.start_inputs import DeclaredStartInputs
from engine.domain.case import CaseId, CaseStatus
from engine.domain.clock import FrozenClock
from engine.domain.conversation import (
    ConfirmedCustomer,
    ContactInfo,
    ConversationId,
    ConversationState,
)
from engine.domain.facts import CarriedFrom, Fact, FactSource, Provenance
from engine.domain.ids import IdGenerator
from engine.domain.traversal import TraversalId
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.vocabulary import InMemoryVocabulary, VocabularyEntry
from engine.routing.catalog import intent_entries
from engine.runtime.offers import OfferWithheld
from engine.runtime.start_inputs import StartInputProblem
from tests.graph_fixtures import load_registry
from tests.runtime.harness import CARRIED, harness
from tests.runtime.vocabulary import ENTRIES, install_test_vocabulary

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
TURN = TurnId(UUID(int=11))
OBJECTIVE = CaseId(UUID(int=12))
RUN = TraversalId(UUID(int=13))
VOCABULARY = InMemoryVocabulary(ENTRIES)


@pytest.fixture(scope="module")
def graph() -> CompiledGraph:
    registry = load_registry(CARRIED, extension_hooks=[install_test_vocabulary])
    return registry.require(GraphRef("carried", 1))


def _sources(
    *,
    reading: Mapping[str, JsonValue] | None = None,
    details: Mapping[str, JsonValue] | None = None,
    opened_at: datetime = NOW,
    confirmation: ConfirmedCustomer | None = None,
    related: RelatedRun | None = None,
) -> StartSources:
    return StartSources(
        turn_id=TURN,
        reading=reading or {},
        objective_id=OBJECTIVE,
        objective_details=details or {},
        objective_opened_at=opened_at,
        confirmation=confirmation,
        related=related,
    )


def _fill(graph: CompiledGraph, sources: StartSources) -> FillResult:
    return fill_start_inputs(graph, sources, vocabulary=VOCABULARY, now=NOW)


def _origins(result: FillResult) -> dict[str, CarriedFrom]:
    return {f.name: f.origin for f in result.filled}


def _offer(value: str, source: FactSource = FactSource.CUSTOMER) -> Fact:
    return Fact(value, Provenance(source=source, observed_at=NOW - timedelta(minutes=5)))


def test_the_reading_wins_and_a_losing_source_is_not_recorded(graph: CompiledGraph) -> None:
    result = _fill(graph, _sources(reading={"period": "PREVIOUS"}, details={"period": "CURRENT"}))

    assert result.inputs["which"].value == "PREVIOUS"
    carried = result.inputs["which"].provenance.carried
    assert carried is not None
    assert (carried.origin, carried.ref) == (CarriedFrom.READING, str(TURN))
    assert result.rejected == ()


def test_a_failed_candidate_is_recorded_and_the_next_source_is_tried(
    graph: CompiledGraph,
) -> None:
    result = _fill(graph, _sources(reading={"period": "October"}, details={"period": "CURRENT"}))

    assert _origins(result) == {"period": CarriedFrom.OBJECTIVE}
    assert [(r.name, r.origin, r.reason) for r in result.rejected] == [
        ("period", CarriedFrom.READING, StartInputProblem.TYPE_MISMATCH)
    ]


def test_a_customer_value_never_fills_an_enterprise_slot(graph: CompiledGraph) -> None:
    result = _fill(graph, _sources(reading={"account_id": "A-1"}))

    assert "account" not in result.inputs
    assert [r.reason for r in result.rejected] == [StartInputProblem.SOURCE_NOT_ALLOWED]


def test_an_old_objective_detail_is_stale(graph: CompiledGraph) -> None:
    result = _fill(
        graph, _sources(details={"customer_ref": "C-1"}, opened_at=NOW - timedelta(hours=2))
    )

    assert result.inputs == {}
    assert [r.reason for r in result.rejected] == [StartInputProblem.STALE]


def test_the_confirmation_fills_the_entry_that_holds_it(graph: CompiledGraph) -> None:
    confirmation = ConfirmedCustomer(ref="acct:C-9", confirmed_at=NOW - timedelta(minutes=10))

    result = _fill(graph, _sources(confirmation=confirmation))

    fact = result.inputs["customer_ref"]
    assert (fact.value, fact.provenance.source) == ("acct:C-9", FactSource.ENTERPRISE)
    assert _origins(result) == {"customer_ref": CarriedFrom.CUSTOMER_CONFIRMATION}


@pytest.mark.parametrize(
    ("ref", "value", "reason"),
    [("acct:C-9", "C-9", None), ("other:C-9", None, FillRejection.OTHER_SCHEME)],
)
def test_a_customer_scheme_fills_the_bare_id_of_that_scheme_only(
    graph: CompiledGraph, ref: str, value: str | None, reason: FillRejection | None
) -> None:
    """The entry holds the id as the customer types it; another scheme does not fill."""
    schemed = InMemoryVocabulary(
        [replace(e, customer_scheme="acct") if e.holds_confirmed_customer else e for e in ENTRIES]
    )
    confirmation = ConfirmedCustomer(ref=ref, confirmed_at=NOW - timedelta(minutes=10))

    result = fill_start_inputs(
        graph, _sources(confirmation=confirmation), vocabulary=schemed, now=NOW
    )

    filled = result.inputs.get("customer_ref")
    assert (filled.value if filled is not None else None) == value
    assert [r.reason for r in result.rejected] == ([reason] if reason is not None else [])


def test_offers_of_an_untied_run_fill_after_every_other_source(graph: CompiledGraph) -> None:
    related = RelatedRun(
        traversal_id=RUN, customer_ref=None, offers={"customer_ref": _offer("C-3")}
    )

    result = _fill(graph, _sources(related=related))

    assert result.inputs["customer_ref"].value == "C-3"
    assert _origins(result) == {"customer_ref": CarriedFrom.OFFER}


@pytest.mark.parametrize(
    ("confirmed", "reason"),
    [(None, FillRejection.CUSTOMER_UNCONFIRMED), ("acct:other", FillRejection.OTHER_CUSTOMER)],
)
def test_a_run_tied_to_a_customer_offers_only_to_that_confirmed_customer(
    graph: CompiledGraph, confirmed: str | None, reason: FillRejection
) -> None:
    related = RelatedRun(
        traversal_id=RUN, customer_ref="acct:C-3", offers={"period": _offer("CURRENT")}
    )
    confirmation = (
        ConfirmedCustomer(ref=confirmed, confirmed_at=NOW) if confirmed is not None else None
    )

    result = _fill(graph, _sources(related=related, confirmation=confirmation))

    assert "which" not in result.inputs
    assert [(r.name, r.reason) for r in result.rejected] == [("period", reason)]
    same = _fill(
        graph,
        _sources(related=related, confirmation=ConfirmedCustomer(ref="acct:C-3", confirmed_at=NOW)),
    )
    assert same.inputs["which"].value == "CURRENT"


def test_enterprise_and_stale_offers_never_cross(graph: CompiledGraph) -> None:
    related = RelatedRun(
        traversal_id=RUN,
        customer_ref=None,
        offers={"period": _offer("CURRENT", FactSource.ENTERPRISE)},
        withheld={"account_id": OfferWithheld.ENTERPRISE, "customer_ref": OfferWithheld.STALE},
    )

    result = _fill(graph, _sources(related=related))

    assert result.inputs == {}
    assert {(r.name, r.reason) for r in result.rejected} == {
        ("period", FillRejection.ENTERPRISE_OFFER),
        ("account_id", FillRejection.ENTERPRISE_OFFER),
        ("customer_ref", StartInputProblem.STALE),
    }


def test_a_retyped_or_removed_vocabulary_entry_fills_nothing(graph: CompiledGraph) -> None:
    retyped = InMemoryVocabulary(
        [*ENTRIES[:1], VocabularyEntry(name="period", type="string", description="x"), ENTRIES[2]]
    )

    result = fill_start_inputs(
        graph, _sources(reading={"customer_ref": "C-1"}), vocabulary=retyped, now=NOW
    )

    assert result.inputs == {}
    assert result.vocabulary_mismatch == ("period",)


def test_the_audit_names_origins_and_hides_pii_values(graph: CompiledGraph) -> None:
    result = _fill(graph, _sources(reading={"customer_ref": "C-1", "period": "CURRENT"}))

    audit = result.audit(VOCABULARY)

    filled = audit["filled"]
    assert isinstance(filled, dict)
    assert filled["period"] == {
        "slot": "which",
        "origin": "READING",
        "ref": str(TURN),
        "source": "CUSTOMER",
        "observed_at": NOW.isoformat(),
        "value": "CURRENT",
    }
    customer = filled["customer_ref"]
    assert isinstance(customer, dict)
    assert "value" not in customer
    assert audit["rejected"] == []


def test_the_audit_never_stores_the_confirmed_account_even_when_not_marked_pii(
    graph: CompiledGraph,
) -> None:
    """The confirmed account is ENTERPRISE data: its value stays out of the stored audit."""
    unflagged = InMemoryVocabulary(
        [
            VocabularyEntry(
                name="customer_ref",
                type="string",
                description="the customer reference",
                holds_confirmed_customer=True,
            ),
            *ENTRIES[1:],
        ]
    )
    confirmation = ConfirmedCustomer(ref="acct:C-9", confirmed_at=NOW - timedelta(minutes=10))
    result = fill_start_inputs(
        graph, _sources(confirmation=confirmation), vocabulary=unflagged, now=NOW
    )

    filled = result.audit(unflagged)["filled"]
    assert isinstance(filled, dict)
    record = filled["customer_ref"]
    assert isinstance(record, dict)
    assert record["source"] == "ENTERPRISE"
    assert "value" not in record


class _RelatedRun:
    def __init__(self, run: TraversalId | None) -> None:
        self.run = run
        self.asked: list[CaseId | None] = []

    async def related_run(
        self,
        objective: CaseId,
        *,
        refers_to: CaseId | None,
        conversation_id: ConversationId,
        customer_ref: str | None,
        now: datetime,
    ) -> TraversalId | None:
        self.asked.append(refers_to)
        return self.run


async def test_declared_start_inputs_reads_the_related_run_offers(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    async with harness(frozen_clock, seeded_ids, graphs_dir=CARRIED) as h:
        first = await h.start("carried@1")
        await h.runtime.deliver_turn(first.traversal_id, h.turn("C-5"))
        registry = load_registry(CARRIED, extension_hooks=[install_test_vocabulary])
        objectives = _RelatedRun(first.traversal_id)
        declared = DeclaredStartInputs(
            uow_factory=h.container.uow_factory,
            graphs=registry,
            objectives=cast(Objectives, objectives),
            vocabulary=VOCABULARY,
        )
        objective = Objective(
            id=OBJECTIVE,
            intent="carried",
            details={},
            status=CaseStatus.OPEN,
            customer_ref=None,
            opened_at=frozen_clock.now(),
            live_run=None,
            last_run=None,
            last_run_status=None,
            last_run_ended_at=None,
        )
        fill = await declared.fill(
            entry=intent_entries(registry.require(GraphRef("carried", 1)), vocabulary=VOCABULARY)[
                0
            ],
            request=None,
            objective=objective,
            state=ConversationState(
                contact=ContactInfo(id=UUID(int=15), channel="cli", user_key="u")
            ),
            turn=Turn(id=TURN),
            conversation_id=ConversationId(UUID(int=14)),
            now=frozen_clock.now(),
        )
    assert fill.inputs["customer_ref"].value == "C-5"
    carried = fill.inputs["customer_ref"].provenance.carried
    assert carried is not None
    assert (carried.origin, carried.ref) == (CarriedFrom.OFFER, str(first.traversal_id))
    assert carried.used is False
