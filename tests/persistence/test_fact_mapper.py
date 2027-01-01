"""The fact JSON in `traversal.frame_stack`: `carried` is optional."""

from datetime import UTC, datetime

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.values import JsonValue
from engine.persistence.postgres.mappers.facts import fact_from_json, fact_to_json

AT = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


def test_a_document_written_before_carried_reads_as_not_carried() -> None:
    stored: dict[str, JsonValue] = {
        "value": "x",
        "source": "CUSTOMER",
        "observed_at": "2026-12-08T10:00:00+00:00",
        "tool_call_id": None,
        "max_age_s": None,
        "realtime": False,
    }

    fact = fact_from_json(stored)

    assert fact.provenance.carried is None
    assert fact_to_json(fact) == stored


def test_a_carried_fact_round_trips() -> None:
    fact = Fact(
        value="x",
        provenance=Provenance(
            source=FactSource.ENTERPRISE,
            observed_at=AT,
            carried=Carried(origin=CarriedFrom.OFFER, ref="run-1"),
        ),
    )

    document = fact_to_json(fact)

    assert isinstance(document, dict)
    assert document["carried"] == {"origin": "OFFER", "ref": "run-1", "used": False}
    assert fact_from_json(document) == fact
