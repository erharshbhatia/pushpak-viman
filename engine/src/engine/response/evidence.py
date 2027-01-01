"""The evidence bundle a consequential response is composed from.

A bundle holds verified facts with their provenance, the outcomes of tool calls (only a
`CONFIRMED` one supports a completed-state claim), decision reason codes, and the traversal
status. It is generic: operations are named by the connector (`<connector>.<operation>`),
facts by their `ctx` path; nothing here knows a tenant or a workflow.

`LLM_PHRASED` responses give the model `as_payload()` and check its text with
`engine.response.validator` against the same bundle.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from engine.domain.facts import FactSource, Provenance
from engine.expr.unknown import Unknown, Value


class ToolOutcomeStatus(StrEnum):
    """The `tool_call` status (ACT protocol); only `CONFIRMED` supports a claim."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceFact:
    """One fact the response may state: its `ctx` path, value, and provenance."""

    path: str
    value: Value
    provenance: Provenance

    @property
    def is_authoritative(self) -> bool:
        """Consequential facts are stated only from enterprise or computed values (graph-format
        §4)."""
        return self.provenance.source in (FactSource.ENTERPRISE, FactSource.COMPUTED)


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolOutcome:
    """The outcome of one tool call: operation name, status, and (for reads) the result."""

    operation: str
    status: ToolOutcomeStatus
    tool_call_id: UUID | None = None
    result: Value = None

    @property
    def is_confirmed(self) -> bool:
        return self.status is ToolOutcomeStatus.CONFIRMED


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceBundle:
    facts: tuple[EvidenceFact, ...] = ()
    tool_outcomes: tuple[ToolOutcome, ...] = ()
    reason_codes: tuple[str, ...] = ()
    traversal_status: str | None = None
    extra_values: tuple[Value, ...] = field(default_factory=tuple)
    """Other values the response may repeat verbatim (e.g. the customer's own answer)."""

    @classmethod
    def from_values(
        cls,
        values: Mapping[str, Value | Unknown],
        *,
        provenance: Provenance,
        tool_outcomes: tuple[ToolOutcome, ...] = (),
    ) -> "EvidenceBundle":
        """A bundle from already-read `ctx` values sharing one provenance; `UNKNOWN`
        values are left out (a missing fact is never evidence)."""
        facts = tuple(
            EvidenceFact(path=path, value=value, provenance=provenance)
            for path, value in values.items()
            if not isinstance(value, Unknown)
        )
        return cls(facts=facts, tool_outcomes=tool_outcomes)

    def confirmed(self) -> tuple[ToolOutcome, ...]:
        return tuple(outcome for outcome in self.tool_outcomes if outcome.is_confirmed)

    def leaf_values(self) -> Iterator[Value]:
        """Every scalar in the bundle's facts, confirmed results, reason codes, and extras."""
        roots: list[Value] = [fact.value for fact in self.facts]
        roots.extend(outcome.result for outcome in self.confirmed())
        roots.extend(self.reason_codes)
        roots.extend(self.extra_values)
        for root in roots:
            yield from _leaves(root)

    def as_payload(self) -> dict[str, Value]:
        """A JSON-safe view for the model: facts by path, confirmed outcomes, reason codes."""
        return {
            "facts": {fact.path: _json_safe(fact.value) for fact in self.facts},
            "confirmed_outcomes": [
                {"operation": outcome.operation, "result": _json_safe(outcome.result)}
                for outcome in self.confirmed()
            ],
            "reason_codes": list(self.reason_codes),
            "traversal_status": self.traversal_status,
        }


def _leaves(value: Value | Unknown) -> Iterator[Value]:
    if isinstance(value, Unknown):
        return
    if isinstance(value, dict):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


def _json_safe(value: Value | Unknown) -> Value:
    if isinstance(value, Unknown):
        return None
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, timedelta):
        return f"{int(value.total_seconds())}s"
    return value
