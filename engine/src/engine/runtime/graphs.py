"""Where the walker gets compiled graphs, and how they become published rows.

`GraphSource` is satisfied by `GraphRegistry`, which processes fill from the database. Running
traversals name their graph versions (root and subgraphs), so a lookup is always by pinned
`id@version`.

Two hashes, with different jobs:
- **`checksum`** (the `graph.checksum` column) is `spec_checksum` of the stored spec document
  exactly as it was written, computed once at publish time. It identifies the stored row and
  is never recomputed from a parsed spec for a comparison: a later engine that adds a
  defaulted field would dump the same graph differently. A graph loaded from the database
  carries its row's checksum (`GraphSource.stored_checksum`).
- **`spec_fingerprint`** is the content identity used to compare two specs (a file against a
  stored version on import, a directly registered graph against a stored row). It is computed
  the same way on both sides, from parsed specs dumped without defaults, so an engine release
  that adds a defaulted field leaves it unchanged. Stored rows are never migrated.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from engine.domain.graph_record import GraphKindName, GraphStatus, PublishedGraph
from engine.domain.traversal import Frame
from engine.domain.values import JsonValue
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.spec.graph import GraphSpec


class GraphSource(Protocol):
    def require(self, ref: GraphRef | str) -> CompiledGraph:
        """The compiled graph `ref`; raises `UnknownGraph` if it is not loaded."""
        ...

    def get(self, ref: GraphRef | str) -> CompiledGraph | None:
        """The compiled graph `ref`, or None if it is not loaded."""
        ...

    def stored_checksum(self, ref: GraphRef) -> str | None:
        """The checksum of the stored row `ref` was loaded from; None for a graph registered
        directly (tests and tools)."""
        ...


class GraphRefresher(Protocol):
    async def refresh(self) -> None:
        """Bring this process's graphs up to date with the database (one load)."""
        ...


@dataclass(frozen=True, slots=True)
class MissingGraphs:
    """Graph versions a traversal needs that this process has not loaded."""

    frames: tuple[GraphRef, ...] = ()
    """Versions of the traversal's own frames: nothing can be visited without them."""
    subgraphs: tuple[GraphRef, ...] = ()
    """Versions the loaded frames may enter later (transitively)."""

    def __bool__(self) -> bool:
        return bool(self.frames or self.subgraphs)

    def refs(self) -> list[str]:
        return sorted(str(ref) for ref in (*self.frames, *self.subgraphs))


def missing_graphs(graphs: GraphSource, frames: Sequence[Frame]) -> MissingGraphs:
    """Which graph versions of `frames`, and of the subgraphs they reach, are not loaded."""
    own = tuple(dict.fromkeys(GraphRef(f.graph_id, f.graph_version) for f in frames))
    missing_frames = tuple(ref for ref in own if graphs.get(ref) is None)
    seen = set(own)
    pending = [ref for ref in own if ref not in missing_frames]
    missing_subgraphs: list[GraphRef] = []
    while pending:
        graph = graphs.get(pending.pop())
        for ref in graph.subgraph_refs() if graph is not None else ():
            if ref in seen:
                continue
            seen.add(ref)
            if graphs.get(ref) is None:
                missing_subgraphs.append(ref)
            else:
                pending.append(ref)
    return MissingGraphs(frames=missing_frames, subgraphs=tuple(missing_subgraphs))


def spec_document(spec: GraphSpec) -> dict[str, JsonValue]:
    """The spec as plain JSON data that `parse_graph_spec` reads back to an equal spec: the
    form a published row stores.

    `serialize_as_any` makes each node dump the fields of its own node type, not only those of
    the `NodeSpecBase` annotation (without it the stored spec cannot be loaded again)."""
    document: dict[str, JsonValue] = spec.model_dump(
        mode="json", by_alias=True, serialize_as_any=True
    )
    return document


def spec_checksum(spec: Mapping[str, JsonValue]) -> str:
    """sha256 of the canonical JSON (sorted keys, no spaces) of a spec document. As the
    `graph.checksum` column it is computed once, over the document as stored (see the module
    docstring); never compare it with one recomputed from a parsed spec."""
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def spec_fingerprint(spec: GraphSpec) -> str:
    """The content identity of a parsed spec: `spec_checksum` of its dump without defaults.
    Equal for two specs that mean the same graph under this engine, including a stored spec
    an older engine dumped before a defaulted field existed. Apply it to both sides."""
    document: dict[str, JsonValue] = spec.model_dump(
        mode="json", by_alias=True, serialize_as_any=True, exclude_defaults=True
    )
    return spec_checksum(document)


def published_graph(
    graph: CompiledGraph,
    *,
    tenant_id: str,
    now: datetime,
    published_by: str,
    scenarios: Sequence[JsonValue] = (),
    note: str | None = None,
) -> PublishedGraph:
    """The `graph` row for a compiled graph: its spec document and that document's checksum.
    `scenarios` (the `tests.yaml` scenarios) and the publisher's `note` are stored with it but
    are not checksummed."""
    spec = spec_document(graph.spec)
    return PublishedGraph(
        tenant_id=tenant_id,
        graph_id=graph.id,
        version=graph.version,
        kind=GraphKindName(graph.kind.value),
        status=GraphStatus.PUBLISHED,
        checksum=spec_checksum(spec),
        spec=spec,
        published_at=now,
        published_by=published_by,
        scenarios=tuple(scenarios),
        note=note,
    )
