"""Facts: `ctx` values with provenance (graph-format §4).

Every value a traversal stores records where it came from, which tool call produced it, and
when. A fact past its freshness window reads as `UNKNOWN`, never as a stale value.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from engine.expr.unknown import Value


class FactSource(StrEnum):
    """Where a value comes from; responses state consequential facts only from `ENTERPRISE`
    or `COMPUTED` values (graph-format §4)."""

    ENTERPRISE = "ENTERPRISE"
    CUSTOMER = "CUSTOMER"
    MODEL = "MODEL"
    COMPUTED = "COMPUTED"


class CarriedFrom(StrEnum):
    """Where a value carried into a run at start came from."""

    READING = "READING"
    """The reading of the message that started the run (ref: the turn id)."""
    OBJECTIVE = "OBJECTIVE"
    """The objective's details (ref: the objective id)."""
    CUSTOMER_CONFIRMATION = "CUSTOMER_CONFIRMATION"
    """The conversation's confirmed customer reference (ref: none)."""
    OFFER = "OFFER"
    """What a related, completed run offered (ref: that run's traversal id)."""
    PLACEMENT = "PLACEMENT"
    """An answer the placement reading found in a message (ref: the question key)."""


@dataclass(frozen=True, slots=True)
class Carried:
    """A fact that entered the run as a start input, and whether a question has used it.

    A question (`COLLECT`, `CHOOSE` with `when_known`) skips or confirms with a carried value
    once, then marks it `used`, so a later re-entry asks normally."""

    origin: CarriedFrom
    ref: str | None = None
    used: bool = False


_ALLOWED_SOURCES: dict[FactSource, frozenset[FactSource]] = {
    FactSource.ENTERPRISE: frozenset({FactSource.ENTERPRISE}),
    FactSource.COMPUTED: frozenset({FactSource.ENTERPRISE, FactSource.COMPUTED}),
    FactSource.CUSTOMER: frozenset(
        {FactSource.CUSTOMER, FactSource.COMPUTED, FactSource.ENTERPRISE}
    ),
    FactSource.MODEL: frozenset(FactSource),
}


def source_allowed(slot: FactSource, fact: FactSource) -> bool:
    """Whether a fact of source `fact` may enter a slot declared with source `slot`: a
    customer-typed value never stands in for verified data."""
    return fact in _ALLOWED_SOURCES[slot]


@dataclass(frozen=True, slots=True, kw_only=True)
class Provenance:
    """Source, producing tool call, observation time, and freshness of one fact.

    `max_age` None means the fact never goes stale. `realtime` facts are fresh only within the
    wake that observed them: once the traversal pauses they must be read again (V010).
    """

    source: FactSource
    observed_at: datetime
    tool_call_id: UUID | None = None
    max_age: timedelta | None = None
    realtime: bool = False
    carried: Carried | None = None
    """Set on a fact carried in at start; None for every other fact."""


@dataclass(frozen=True, slots=True)
class Fact:
    value: Value
    provenance: Provenance

    def is_fresh(self, *, now: datetime, wake_started_at: datetime) -> bool:
        """Whether the value may still be read (otherwise it reads as `UNKNOWN`)."""
        observed = self.provenance.observed_at
        if self.provenance.realtime and observed < wake_started_at:
            return False
        max_age = self.provenance.max_age
        return max_age is None or now - observed <= max_age
