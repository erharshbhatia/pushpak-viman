"""Filling a workflow's start inputs from what the conversation already knows.

`fill_start_inputs` is pure: for each name the starting graph `accepts`, in declaration
order, it tries the sources in precedence order (rule 4) — the reading of the current
message, the objective's details, the confirmed customer reference, the offers of the related
completed run — and keeps the first candidate that passes `check_start_input` (rule 5). Every
candidate that fails a check is recorded with its reason; one that lost on precedence is not.
Only declared names cross; an `ENTERPRISE` offer never crosses (rule 8); a related run tied
to another customer, or to one while no confirmation is present, offers nothing.

`DeclaredStartInputs` (`conversation/start_inputs.py`, the `StartInputs` port) loads what
the fill needs and turns its `FillResult` into the `StartFill` dispatch starts with.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from engine.domain.case import CaseId
from engine.domain.conversation import ConfirmedCustomer
from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue, decode_value, encode_value
from engine.expr.unknown import Unknown
from engine.graph.compiled import CompiledGraph
from engine.graph.vocabulary import Vocabulary, VocabularyEntry, vocabulary_mismatch
from engine.runtime.offers import OfferWithheld
from engine.runtime.start_inputs import StartInputProblem, check_start_input


class FillRejection(StrEnum):
    OTHER_CUSTOMER = "OTHER_CUSTOMER"
    """The related run is tied to a customer other than the confirmed one."""
    CUSTOMER_UNCONFIRMED = "CUSTOMER_UNCONFIRMED"
    """The related run is tied to a customer, and no confirmation is present."""
    ENTERPRISE_OFFER = "ENTERPRISE_OFFER"
    """Stored enterprise data is not read back to decide."""
    OTHER_SCHEME = "OTHER_SCHEME"
    """The confirmed reference has another scheme than the entry's `customer_scheme`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class RelatedRun:
    traversal_id: TraversalId
    customer_ref: str | None
    """The reference of the run's objective (its `support_case`)."""
    offers: Mapping[str, Fact] = field(default_factory=dict)
    withheld: Mapping[str, OfferWithheld] = field(default_factory=dict)


@dataclass(frozen=True, slots=True, kw_only=True)
class StartSources:
    turn_id: TurnId
    reading: Mapping[str, JsonValue]
    """The starting request's details, by vocabulary name (part 3 drops other keys)."""
    objective_id: CaseId
    objective_details: Mapping[str, JsonValue]
    objective_opened_at: datetime
    """The observed time of a detail (no per-detail time is stored)."""
    confirmation: ConfirmedCustomer | None
    """Already lapse-checked at turn load."""
    related: RelatedRun | None


@dataclass(frozen=True, slots=True)
class FilledInput:
    name: str
    slot: str
    origin: CarriedFrom
    ref: str | None
    source: FactSource
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class RejectedCandidate:
    name: str
    origin: CarriedFrom
    reason: FillRejection | StartInputProblem


@dataclass(frozen=True, slots=True)
class FillResult:
    inputs: Mapping[str, Fact] = field(default_factory=dict)
    """Keyed by `ctx` slot, ready for `StartRequest.inputs`."""
    filled: tuple[FilledInput, ...] = ()
    rejected: tuple[RejectedCandidate, ...] = ()
    vocabulary_mismatch: tuple[str, ...] = ()
    """Accepted names the vocabulary no longer has with this type: nothing is filled."""

    def audit(self, vocabulary: Vocabulary) -> dict[str, JsonValue]:
        """Which value came from where; values only for entries that are not PII."""
        filled: dict[str, JsonValue] = {}
        for item in self.filled:
            entry = vocabulary.get(item.name)
            record: dict[str, JsonValue] = {
                "slot": item.slot,
                "origin": item.origin.value,
                "ref": item.ref,
                "source": item.source.value,
                "observed_at": item.observed_at.isoformat(),
            }
            # An ENTERPRISE value (the confirmed account) is never stored, whatever the flag.
            if entry is not None and not entry.pii and item.source is not FactSource.ENTERPRISE:
                record["value"] = encode_value(self.inputs[item.slot].value)
            filled[item.name] = record
        return {
            "filled": filled,
            "rejected": [
                {"name": r.name, "origin": r.origin.value, "reason": r.reason.value}
                for r in self.rejected
            ],
            "vocabulary_mismatch": list(self.vocabulary_mismatch),
        }


def fill_start_inputs(
    graph: CompiledGraph, sources: StartSources, *, vocabulary: Vocabulary, now: datetime
) -> FillResult:
    """The start inputs `graph` takes from `sources` (no I/O; deterministic)."""
    spec = graph.spec
    mismatch = vocabulary_mismatch(spec, vocabulary)
    if mismatch:
        return FillResult(vocabulary_mismatch=mismatch)
    inputs: dict[str, Fact] = {}
    filled: list[FilledInput] = []
    rejected: list[RejectedCandidate] = []
    for name, slot_name in spec.accepted_slots().items():
        slot = spec.context[slot_name]
        for origin, candidate in _candidates(name, sources, vocabulary, now):
            if isinstance(candidate, FillRejection | StartInputProblem):
                rejected.append(RejectedCandidate(name, origin, candidate))
                continue
            entered = check_start_input(slot, candidate, types=graph.local_types, now=now)
            if isinstance(entered, StartInputProblem):
                rejected.append(RejectedCandidate(name, origin, entered))
                continue
            inputs[slot_name] = entered
            carried = entered.provenance.carried
            filled.append(
                FilledInput(
                    name=name,
                    slot=slot_name,
                    origin=origin,
                    ref=carried.ref if carried is not None else None,
                    source=entered.provenance.source,
                    observed_at=entered.provenance.observed_at,
                )
            )
            break
    return FillResult(inputs=inputs, filled=tuple(filled), rejected=tuple(rejected))


type Candidate = Fact | FillRejection | StartInputProblem


def _candidates(
    name: str, sources: StartSources, vocabulary: Vocabulary, now: datetime
) -> list[tuple[CarriedFrom, Candidate]]:
    found: list[tuple[CarriedFrom, Candidate]] = []
    said = sources.reading.get(name)
    if said is not None:
        found.append(
            (
                CarriedFrom.READING,
                _customer_fact(said, CarriedFrom.READING, str(sources.turn_id), now),
            )
        )
    detail = sources.objective_details.get(name)
    if detail is not None:
        found.append(
            (
                CarriedFrom.OBJECTIVE,
                _customer_fact(
                    detail,
                    CarriedFrom.OBJECTIVE,
                    str(sources.objective_id),
                    sources.objective_opened_at,
                ),
            )
        )
    holder = vocabulary.confirmed_customer_entry()
    confirmation = sources.confirmation
    if holder is not None and holder.name == name and confirmation is not None:
        found.append((CarriedFrom.CUSTOMER_CONFIRMATION, _confirmed(confirmation, holder)))
    related = sources.related
    if related is not None and (name in related.offers or name in related.withheld):
        found.append((CarriedFrom.OFFER, _offer(name, related, confirmation)))
    return found


def _customer_fact(
    value: JsonValue, origin: CarriedFrom, ref: str, observed: datetime
) -> Fact | StartInputProblem:
    """A value the customer said (the reading, or the objective's details): `CUSTOMER`."""
    decoded = decode_value(value)
    if isinstance(decoded, Unknown):
        return StartInputProblem.TYPE_MISMATCH
    provenance = Provenance(
        source=FactSource.CUSTOMER, observed_at=observed, carried=Carried(origin=origin, ref=ref)
    )
    return Fact(value=decoded, provenance=provenance)


def _confirmed(confirmation: ConfirmedCustomer, holder: VocabularyEntry) -> Fact | FillRejection:
    """Recorded as `ENTERPRISE`, observed when it was confirmed (only the link write,
    run after an enterprise lookup the customer chose from, sets it). With the entry's
    `customer_scheme`, the `<id>` of a `<scheme>:<id>` reference of that scheme."""
    value = confirmation.ref
    if holder.customer_scheme is not None:
        scheme, _, bare = confirmation.ref.partition(":")
        if scheme != holder.customer_scheme or not bare:
            return FillRejection.OTHER_SCHEME
        value = bare
    provenance = Provenance(
        source=FactSource.ENTERPRISE,
        observed_at=confirmation.confirmed_at,
        carried=Carried(origin=CarriedFrom.CUSTOMER_CONFIRMATION),
    )
    return Fact(value=value, provenance=provenance)


def _offer(
    name: str, related: RelatedRun, confirmation: ConfirmedCustomer | None
) -> Fact | FillRejection | StartInputProblem:
    if related.customer_ref is not None:
        if confirmation is None:
            return FillRejection.CUSTOMER_UNCONFIRMED
        if confirmation.ref != related.customer_ref:
            return FillRejection.OTHER_CUSTOMER
    withheld = related.withheld.get(name)
    if withheld is OfferWithheld.ENTERPRISE:
        return FillRejection.ENTERPRISE_OFFER
    if withheld is not None:
        return StartInputProblem.STALE
    fact = related.offers[name]
    if fact.provenance.source is FactSource.ENTERPRISE:
        return FillRejection.ENTERPRISE_OFFER
    return fact
