"""Stored graphs: published versions, the working draft, and the active pointer.

A published version (`graph` table) is immutable once published; only its
status moves from PUBLISHED to RETIRED. A draft (`graph_draft`) is the one working copy per
graph id and may hold an invalid document. The active pointer (`graph_active`) names the
published version new traversals of a root graph start on.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from engine.domain.values import JsonValue


class GraphStatus(StrEnum):
    PUBLISHED = "PUBLISHED"
    RETIRED = "RETIRED"


class GraphKindName(StrEnum):
    ROOT = "ROOT"
    SUBGRAPH = "SUBGRAPH"


@dataclass(frozen=True, slots=True, kw_only=True)
class PublishedGraph:
    tenant_id: str
    graph_id: str
    version: int
    kind: GraphKindName
    status: GraphStatus
    checksum: str
    """sha256 of the canonical JSON of `spec` exactly as stored, computed once when the row
    was written. It identifies the row; content comparisons use `spec_fingerprint` on parsed
    specs instead (`runtime.graphs`), because a later engine may dump the same graph with
    more (defaulted) fields."""
    spec: Mapping[str, JsonValue]
    published_at: datetime
    published_by: str
    layout: Mapping[str, JsonValue] | None = None
    """Canvas positions as the builder saved them; not part of the checksum."""
    scenarios: tuple[JsonValue, ...] = ()
    """The `tests.yaml` scenarios the version was published with."""
    retired_at: datetime | None = None
    retired_by: str | None = None
    note: str | None = None
    """The publisher's change note (1 to 500 characters), when one was given; not part of the
    checksum. Imported and preview rows have none."""


@dataclass(frozen=True, slots=True, kw_only=True)
class GraphVersionRef:
    """One stored version without its spec: what a reload poll reads to find new versions, fetching
    full rows only for those."""

    graph_id: str
    version: int
    kind: GraphKindName
    status: GraphStatus
    checksum: str


@dataclass(frozen=True, slots=True, kw_only=True)
class GraphDraft:
    """The working copy of one graph id. `spec` is the raw document the builder sent."""

    tenant_id: str
    graph_id: str
    kind: GraphKindName
    revision: int
    """Optimistic-concurrency token: 1 on create, +1 per save."""
    spec: Mapping[str, JsonValue]
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str
    base_version: int | None = None
    """The published version the draft started from, if any."""
    layout: Mapping[str, JsonValue] | None = None
    scenarios: tuple[JsonValue, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ActiveVersion:
    """The version of a root graph that new traversals start on (exactly one per graph id)."""

    tenant_id: str
    graph_id: str
    version: int
    activated_at: datetime
    activated_by: str
