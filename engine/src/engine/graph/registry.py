"""Graph registry: compiled graphs by `id@version` plus the active version per graph id.

What the walker, the runtime and the conversation layer read (graph-format §11).
Processes fill it from the database (`application.builder.loader.GraphCatalogLoader`); tests
and tools may register graphs directly. Published versions are immutable: registering a
different graph under an existing `id@version` is refused.

Readers never see a half-built state: the graphs and the active map live in one frozen
`RegistrySnapshot` that `install` replaces with a single assignment. Graphs are only ever
added, so two lookups in one turn can at most see a newer snapshot with more graphs.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from engine.domain.errors import EngineError
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.validation import GraphReport, validate_path


class GraphVersionConflict(EngineError):
    """A different graph is already registered under this `id@version`."""


class UnknownGraph(EngineError):
    """No graph is registered under this `id@version`."""


@dataclass(frozen=True, slots=True)
class RegistrySnapshot:
    """One consistent view: every resolvable graph and the active version of each root."""

    graphs: Mapping[GraphRef, CompiledGraph] = field(default_factory=dict)
    active: Mapping[str, GraphRef] = field(default_factory=dict)
    """Graph id → the version new traversals start on (root graphs only)."""
    generation: int = 0
    """Bumped on every change, so derived views (the intent catalog) know to rebuild."""
    refs: tuple[GraphRef, ...] = ()
    checksums: Mapping[GraphRef, str] = field(default_factory=dict)
    """The stored row checksum of every graph loaded from the database (not of graphs
    registered directly). See `runtime.graphs` for what the checksum is and is not."""

    @classmethod
    def of(
        cls,
        graphs: Mapping[GraphRef, CompiledGraph],
        active: Mapping[str, GraphRef],
        *,
        generation: int,
        checksums: Mapping[GraphRef, str] | None = None,
    ) -> "RegistrySnapshot":
        missing = sorted(str(ref) for ref in active.values() if ref not in graphs)
        if missing:
            raise UnknownGraph(f"active versions {missing} are not registered")
        stored = {ref: value for ref, value in (checksums or {}).items() if ref in graphs}
        return cls(
            graphs=MappingProxyType(dict(graphs)),
            active=MappingProxyType(dict(active)),
            generation=generation,
            refs=tuple(sorted(graphs)),
            checksums=MappingProxyType(stored),
        )


class GraphRegistry:
    def __init__(self) -> None:
        self._snapshot = RegistrySnapshot()

    @property
    def snapshot(self) -> RegistrySnapshot:
        return self._snapshot

    @property
    def generation(self) -> int:
        return self._snapshot.generation

    def install(
        self,
        graphs: Mapping[GraphRef, CompiledGraph],
        active: Mapping[str, GraphRef],
        *,
        checksums: Mapping[GraphRef, str] | None = None,
    ) -> None:
        """Replace the whole view at once. Every graph already registered must stay with the
        same spec (published versions are immutable); `active` must name
        registered graphs. `checksums` are the stored row checksums of graphs loaded from the
        database; ones already recorded are kept. Raises `GraphVersionConflict` /
        `UnknownGraph` and changes nothing."""
        current = self._snapshot
        for ref, graph in current.graphs.items():
            replacement = graphs.get(ref)
            if replacement is None:
                raise GraphVersionConflict(f"{ref} would disappear from the registry")
            if replacement is not graph and replacement.spec != graph.spec:
                raise GraphVersionConflict(f"{ref} is already registered with different content")
        self._snapshot = RegistrySnapshot.of(
            graphs,
            active,
            generation=current.generation + 1,
            checksums={**(checksums or {}), **current.checksums},
        )

    def register(self, graph: CompiledGraph) -> None:
        """Add a validated graph; idempotent for an identical spec."""
        current = self._snapshot
        existing = current.graphs.get(graph.ref)
        if existing is not None and existing.spec != graph.spec:
            raise GraphVersionConflict(
                f"{graph.ref} is already registered with different content; bump the version"
            )
        self._snapshot = RegistrySnapshot.of(
            {**current.graphs, graph.ref: graph},
            current.active,
            generation=current.generation + 1,
            checksums=current.checksums,
        )

    def activate(self, ref: GraphRef | str) -> None:
        """Make a registered root graph version the active one of its graph id (tests and
        tools; processes take the active map from the database)."""
        graph = self.require(ref)
        if not graph.is_root:
            raise ValueError(f"{graph.ref} is a subgraph; only root graphs have an active version")
        current = self._snapshot
        self._snapshot = RegistrySnapshot.of(
            current.graphs,
            {**current.active, graph.id: graph.ref},
            generation=current.generation + 1,
            checksums=current.checksums,
        )

    def get(self, ref: GraphRef | str) -> CompiledGraph | None:
        parsed = GraphRef.parse(ref) if isinstance(ref, str) else ref
        return self._snapshot.graphs.get(parsed) if parsed is not None else None

    def require(self, ref: GraphRef | str) -> CompiledGraph:
        graph = self.get(ref)
        if graph is None:
            raise UnknownGraph(f"graph {ref} is not registered")
        return graph

    def stored_checksum(self, ref: GraphRef) -> str | None:
        """The checksum of the stored row `ref` was loaded from (None: registered directly)."""
        return self._snapshot.checksums.get(ref)

    def refs(self) -> list[GraphRef]:
        return list(self._snapshot.refs)

    def roots(self) -> list[CompiledGraph]:
        """Every registered root graph version (all versions, not only the active ones)."""
        snapshot = self._snapshot
        return [snapshot.graphs[ref] for ref in snapshot.refs if snapshot.graphs[ref].is_root]

    def active(self, graph_id: str) -> GraphRef | None:
        """The version new traversals of `graph_id` start on, if it has one."""
        return self._snapshot.active.get(graph_id)

    def active_roots(self) -> list[CompiledGraph]:
        """The active version of every root graph, by graph id: what routing offers."""
        snapshot = self._snapshot
        graphs = (snapshot.graphs[ref] for _, ref in sorted(snapshot.active.items()))
        return [graph for graph in graphs if graph.is_root]

    def __iter__(self) -> Iterator[CompiledGraph]:
        snapshot = self._snapshot
        return iter(snapshot.graphs[ref] for ref in snapshot.refs)

    def __len__(self) -> int:
        return len(self._snapshot.graphs)

    def load_dir(self, path: Path, env: ValidationEnv) -> list[GraphReport]:
        """Validate every graph under `path`; return all reports and register the graphs that
        are valid and whose subgraphs (transitively) are valid or already registered.

        For tests and tools only: processes load stored graphs from the database,
        and files enter the database through `rengine graph import`."""
        reports = validate_path(path, env)
        valid = {r.graph.ref: r.graph for r in reports if r.is_valid and r.graph is not None}
        changed = True
        while changed:
            changed = False
            for ref, graph in list(valid.items()):
                missing = [s for s in graph.subgraph_refs() if s not in valid and s not in self]
                if missing:
                    del valid[ref]
                    changed = True
        for graph in valid.values():
            self.register(graph)
        return reports

    def __contains__(self, ref: object) -> bool:
        return isinstance(ref, GraphRef) and ref in self._snapshot.graphs
