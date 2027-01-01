"""`types` and `context` sections (graph-format §3-§4)."""

import re
from datetime import datetime, timedelta

from pydantic import Field, field_validator

from engine.domain.facts import FactSource, Provenance
from engine.expr.functions import parse_duration
from engine.graph.spec.common import FieldSpec, SpecModel, is_duration_literal

__all__ = ["FRESHNESS_CLASSES", "ContextSlotSpec", "FactSource", "TypeDeclSpec"]


REALTIME = "REALTIME"
_FRESHNESS_WINDOWS = {
    "NEAR": timedelta(minutes=1),
    "SLOW": timedelta(hours=1),
    "STATIC": timedelta(days=1),
}
FRESHNESS_CLASSES = frozenset({REALTIME, *_FRESHNESS_WINDOWS})


def freshness_max_age(freshness: str | None) -> timedelta | None:
    if freshness is None or freshness == REALTIME:
        return None
    window = _FRESHNESS_WINDOWS.get(freshness)
    return window if window is not None else parse_duration(freshness)


class TypeDeclSpec(SpecModel):
    """A local type (`local.<Name>`)."""

    fields: dict[str, FieldSpec] = Field(default_factory=dict)


class ContextSlotSpec(SpecModel):
    """One declared `ctx` slot: its type, where values come from, freshness, PII flag."""

    type: str
    source: FactSource
    freshness: str | None = None
    pii: bool = False
    pattern: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """The form a customer-given value takes (a full-match regex). A value the
    placement reading supplies for the slot from the message must match it."""
    describe: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """Value reading: what the slot holds, in a few plain words, shown to the value
    reading next to the slot's name (omitted from the stored document when unset)."""

    @field_validator("pattern")
    @classmethod
    def _pattern_compiles(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as error:
                raise ValueError(f"pattern does not compile: {error}") from error
        return value

    @field_validator("freshness")
    @classmethod
    def _freshness_class_or_duration(cls, value: str | None) -> str | None:
        if value is None or value in FRESHNESS_CLASSES or is_duration_literal(value):
            return value
        raise ValueError("freshness must be REALTIME, NEAR, SLOW, STATIC, or a duration")


def observation(declared: ContextSlotSpec | None, now: datetime) -> Provenance:
    freshness = declared.freshness if declared is not None else None
    return Provenance(
        source=declared.source if declared is not None else FactSource.COMPUTED,
        observed_at=now,
        max_age=freshness_max_age(freshness),
        realtime=freshness == REALTIME,
    )
