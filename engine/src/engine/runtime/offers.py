"""What an ended run offers a later start.

A root graph's `offers` name plain `ctx.<slot>` paths. Once the run has `COMPLETED`, the
values are read from its stored root frame, each keeping its own provenance and marked as
carried from that run. Only safe values cross: a failed, cancelled or still-open run offers
nothing; an `ENTERPRISE` fact is withheld (stored enterprise data is never read back to
decide: the new run reads it again); a `REALTIME` fact was read in another
wake and a stale fact is past its window, so both are withheld too.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource
from engine.domain.traversal import Traversal, TraversalStatus
from engine.graph.compiled import CompiledGraph
from engine.graph.spec.common import ctx_slot


class OfferWithheld(StrEnum):
    ENTERPRISE = "ENTERPRISE"
    REALTIME = "REALTIME"
    STALE = "STALE"


@dataclass(frozen=True, slots=True)
class OfferedFacts:
    """The facts an ended run offers, by vocabulary name, and the names it withheld (why)."""

    facts: dict[str, Fact] = field(default_factory=dict)
    withheld: dict[str, OfferWithheld] = field(default_factory=dict)


def offered_facts(graph: CompiledGraph, ended: Traversal, *, now: datetime) -> OfferedFacts:
    """`ended`'s offers under `graph` (the root graph version it ran)."""
    if ended.status is not TraversalStatus.COMPLETED or not ended.frames:
        return OfferedFacts()
    root = ended.frames[0]
    if (root.graph_id, root.graph_version) != (graph.id, graph.version):
        return OfferedFacts()
    offered = OfferedFacts()
    origin = Carried(origin=CarriedFrom.OFFER, ref=str(ended.id))
    for name, offer in graph.spec.offers.items():
        fact = root.ctx.get(ctx_slot(offer.value))
        if fact is None:
            continue
        provenance = fact.provenance
        max_age = provenance.max_age
        if provenance.source is FactSource.ENTERPRISE:
            offered.withheld[name] = OfferWithheld.ENTERPRISE
        elif provenance.realtime:
            offered.withheld[name] = OfferWithheld.REALTIME
        elif max_age is not None and now - provenance.observed_at > max_age:
            offered.withheld[name] = OfferWithheld.STALE
        else:
            offered.facts[name] = replace(fact, provenance=replace(provenance, carried=origin))
    return offered
