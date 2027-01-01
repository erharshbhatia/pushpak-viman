"""JSON form of facts (value + provenance) inside `traversal.frame_stack`."""

from collections.abc import Mapping
from datetime import timedelta

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.values import JsonValue, ValueDecodeError, decode_value, encode_value
from engine.expr.unknown import Unknown
from engine.persistence.postgres.mappers.json_fields import (
    boolean,
    iso,
    number,
    obj,
    opt_uuid,
    string,
    timestamp,
    uuid_text,
)


def fact_to_json(fact: Fact) -> JsonValue:
    provenance = fact.provenance
    max_age = provenance.max_age
    document: dict[str, JsonValue] = {
        "value": encode_value(fact.value),
        "source": provenance.source.value,
        "observed_at": iso(provenance.observed_at),
        "tool_call_id": uuid_text(provenance.tool_call_id),
        "max_age_s": None if max_age is None else max_age.total_seconds(),
        "realtime": provenance.realtime,
    }
    carried = provenance.carried
    if carried is not None:
        # Written only when set: facts that were not carried keep their stored shape.
        document["carried"] = {
            "origin": carried.origin.value,
            "ref": carried.ref,
            "used": carried.used,
        }
    return document


def fact_from_json(data: JsonValue) -> Fact:
    doc = obj(data, "fact")
    value = decode_value(doc.get("value"))
    if isinstance(value, Unknown):
        raise ValueDecodeError("fact: a stored fact cannot be UNKNOWN")
    max_age = doc.get("max_age_s")
    provenance = Provenance(
        source=FactSource(string(doc.get("source"), "fact.source")),
        observed_at=timestamp(doc.get("observed_at"), "fact.observed_at"),
        tool_call_id=opt_uuid(doc.get("tool_call_id"), "fact.tool_call_id"),
        max_age=None if max_age is None else timedelta(seconds=number(max_age, "fact.max_age")),
        realtime=boolean(doc.get("realtime", False), "fact.realtime"),
        carried=_carried(doc.get("carried")),
    )
    return Fact(value=value, provenance=provenance)


def _carried(data: JsonValue) -> Carried | None:
    if data is None:
        return None
    doc = obj(data, "fact.carried")
    ref = doc.get("ref")
    return Carried(
        origin=CarriedFrom(string(doc.get("origin"), "fact.carried.origin")),
        ref=None if ref is None else string(ref, "fact.carried.ref"),
        used=boolean(doc.get("used", False), "fact.carried.used"),
    )


def facts_to_json(facts: Mapping[str, Fact]) -> JsonValue:
    return {name: fact_to_json(fact) for name, fact in facts.items()}


def facts_from_json(data: JsonValue) -> dict[str, Fact]:
    return {name: fact_from_json(item) for name, item in obj(data, "facts").items()}
