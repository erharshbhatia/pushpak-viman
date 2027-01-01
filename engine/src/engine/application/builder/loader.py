"""The database-backed graph registry: load stored graphs, keep them fresh.

`GraphCatalogLoader.load()` reads, in one unit of work, the active pointers first and then the
refs of every resolvable version (PUBLISHED and RETIRED, `list_resolvable_refs`), fetches the
full rows only of versions the registry does not hold yet, compiles them with this process's
validation environment, and installs the new view in one swap. Published specs are immutable,
so a reload compiles only new `id@version`s; the active map is always replaced. Pointers are
read before rows: a pointer is committed only after its row, so every row a pointer names is
visible to the later read.

Tolerant by design: a stored version was valid when it was published and traversals may be
pinned to it, so
- lint errors under this engine are logged (`graph.load.lint_drift`) and the graph is still
  registered;
- a spec that does not parse or compile is logged (`graph.load.broken`) and left out;
  traversals pinned to it fail with `UnknownGraph` as they would for any missing graph;
- a graph is registered only with every subgraph it reaches (`graph.load.missing_subgraph`
  otherwise, retried on every load): an unresolved subgraph (V012) is never lint drift.

Each loaded graph keeps its stored row checksum in the registry (`runtime.graphs`), so a
traversal start checks the row by checksum instead of dumping the spec again.

`GraphReloader.run()` is the background task every process runs: reload on each
`GraphChangeNotifier` announcement and at least every poll interval (the safety net).
`refresh()` is the read-through the runtime awaits when a traversal needs a version this
process has not loaded yet (`GraphRefresher`).
"""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from engine.domain.graph_record import ActiveVersion, GraphVersionRef, PublishedGraph
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.positions import SourceMap
from engine.graph.registry import GraphRegistry
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.subgraphs import MappingSubgraphResolver, SubgraphSummary
from engine.graph.validation import validate_spec
from engine.observability.logging import get_logger
from engine.persistence.ports.graph_notifier import GraphChangeNotifier
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

log = get_logger(__name__)

PAGE_SIZE = 100
SEED_HINT = "rengine graph import graphs/ --activate (or: make seed-graphs)"
UNRESOLVED_SUBGRAPH = "V012"


@dataclass(frozen=True, slots=True, kw_only=True)
class LoadReport:
    """What one load changed and what the registry holds afterwards."""

    added: tuple[str, ...] = ()
    """`id@version`s compiled and registered by this load."""
    broken: tuple[str, ...] = ()
    """Stored versions left out because they do not parse or compile (first report only)."""
    missing_subgraph: tuple[str, ...] = ()
    """Versions left out by this load because a subgraph they reach is not loaded."""
    lint_drift: tuple[str, ...] = ()
    """Versions registered although they fail lint under this engine."""
    graphs: int = 0
    active: tuple[str, ...] = ()
    """The active `id@version` of every root graph after the load."""


@dataclass(frozen=True, slots=True)
class _Stored:
    refs: tuple[GraphVersionRef, ...]
    rows: tuple[PublishedGraph, ...]
    """Full rows of the versions the registry did not hold (the others are not fetched)."""
    pointers: tuple[ActiveVersion, ...]


class GraphCatalogLoader:
    """Fills one `GraphRegistry` from the database. Loads never overlap (one lock)."""

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        registry: GraphRegistry,
        env: ValidationEnv,
        tenant_id: str,
        page_size: int = PAGE_SIZE,
    ) -> None:
        self._uow_factory = uow_factory
        self._registry = registry
        self._env = env
        self._tenant_id = tenant_id
        self._page_size = page_size
        self._lock = asyncio.Lock()
        self._broken: dict[GraphRef, str] = {}
        """Versions already reported broken, with the checksum they had (not retried)."""
        self._missing: set[GraphRef] = set()
        """Versions already reported for a missing subgraph (retried, reported once)."""
        self._reported_empty = False

    @property
    def registry(self) -> GraphRegistry:
        return self._registry

    async def load(self) -> LoadReport:
        """Bring the registry up to date with the database; see the module docstring."""
        async with self._lock:
            stored = await self._read()
            return self._install(stored)

    async def refresh(self) -> None:
        """`GraphRefresher`: one load (the runtime's read-through on a registry miss)."""
        await self.load()

    async def _read(self) -> _Stored:
        async with self._uow_factory() as uow:
            pointers = await self._pointers(uow)
            refs = await self._refs(uow)
            rows: list[PublishedGraph] = []
            for ref in refs:
                key = GraphRef(ref.graph_id, ref.version)
                if key in self._registry or self._broken.get(key) == ref.checksum:
                    continue
                row = await uow.graphs.get(self._tenant_id, ref.graph_id, ref.version)
                if row is not None:
                    rows.append(row)
        return _Stored(refs=refs, rows=tuple(rows), pointers=pointers)

    async def _pointers(self, uow: UnitOfWork) -> tuple[ActiveVersion, ...]:
        pointers: list[ActiveVersion] = []
        after: Cursor | None = None
        while True:
            page = await uow.active_graphs.list_active(
                self._tenant_id, limit=self._page_size, after=after
            )
            pointers.extend(page.items)
            if page.next_cursor is None:
                return tuple(pointers)
            after = page.next_cursor

    async def _refs(self, uow: UnitOfWork) -> tuple[GraphVersionRef, ...]:
        refs: list[GraphVersionRef] = []
        after: Cursor | None = None
        while True:
            page = await uow.graphs.list_resolvable_refs(
                self._tenant_id, limit=self._page_size, after=after
            )
            refs.extend(page.items)
            if page.next_cursor is None:
                return tuple(refs)
            after = page.next_cursor

    def _install(self, stored: _Stored) -> LoadReport:
        snapshot = self._registry.snapshot
        graphs: dict[GraphRef, CompiledGraph] = dict(snapshot.graphs)
        parsed: dict[GraphRef, tuple[PublishedGraph, GraphSpec]] = {}
        for row in stored.rows:
            spec = self._parse(row)
            if spec is not None:
                parsed[_ref(row)] = (row, spec)
        resolver = MappingSubgraphResolver(
            {str(ref): SubgraphSummary.of(graph.spec) for ref, graph in graphs.items()}
        )
        for _, spec in parsed.values():
            resolver.add(SubgraphSummary.of(spec))
        compiled: dict[GraphRef, CompiledGraph] = {}
        drifted: list[str] = []
        for ref, (row, spec) in parsed.items():
            graph = self._compile(row, spec, resolver, drifted)
            if graph is not None:
                compiled[ref] = graph
        missing = self._drop_incomplete(compiled, graphs)
        graphs.update(compiled)
        active = self._active_map(stored.pointers, graphs, snapshot.active)
        checksums = {ref: parsed[ref][0].checksum for ref in compiled}
        if compiled or dict(snapshot.active) != active:
            self._registry.install(graphs, active, checksums=checksums)
        report = LoadReport(
            added=tuple(str(ref) for ref in compiled),
            broken=tuple(
                str(_ref(row))
                for row in stored.rows
                if _ref(row) not in graphs and _ref(row) not in missing
            ),
            missing_subgraph=tuple(str(ref) for ref in sorted(missing)),
            lint_drift=tuple(ref for ref in drifted if GraphRef.parse(ref) in compiled),
            graphs=len(graphs),
            active=tuple(str(ref) for _, ref in sorted(active.items())),
        )
        self._log(report, stored)
        return report

    def _parse(self, row: PublishedGraph) -> GraphSpec | None:
        ref = _ref(row)
        parsed = parse_graph_spec(row.spec, SourceMap.empty(f"db:{ref}"))
        if isinstance(parsed, list):
            codes = sorted({d.code for d in parsed})
            self._mark_broken(row, reason="parse", codes=codes, first=parsed[0].message)
            return None
        if (parsed.graph.id, parsed.graph.version) != (row.graph_id, row.version):
            self._mark_broken(row, reason="ref_mismatch", codes=[], first=parsed.ref)
            return None
        return parsed

    def _compile(
        self,
        row: PublishedGraph,
        spec: GraphSpec,
        resolver: MappingSubgraphResolver,
        drifted: list[str],
    ) -> CompiledGraph | None:
        ref = _ref(row)
        try:
            compiled, diagnostics = validate_spec(spec, self._env, subgraphs=resolver)
        except Exception as error:
            # One unreadable stored graph must not stop the process from starting or
            # reloading; it is reported and left out, like a spec that does not parse.
            self._mark_broken(row, reason="compile", codes=[], first=type(error).__name__)
            return None
        if compiled.issues:
            codes = sorted({issue.code for issue in compiled.issues})
            self._mark_broken(row, reason="compile", codes=codes, first=compiled.issues[0].message)
            return None
        # An unresolved subgraph is not drift: `_drop_incomplete` leaves such a graph out.
        errors = [d for d in diagnostics if d.is_error and d.code != UNRESOLVED_SUBGRAPH]
        if errors:
            drifted.append(str(ref))
            log.warning(
                "graph.load.lint_drift",
                graph=str(ref),
                codes=sorted({d.code for d in errors}),
                errors=len(errors),
            )
        return compiled

    def _drop_incomplete(
        self, compiled: dict[GraphRef, CompiledGraph], registered: Mapping[GraphRef, CompiledGraph]
    ) -> set[GraphRef]:
        """Remove from `compiled` every graph whose subgraph closure is not fully available
        (registered already, or compiled in this load), to a fixpoint like
        `GraphRegistry.load_dir`; return what was removed. A traversal must never start on a
        root whose subgraph this process cannot enter."""
        dropped: dict[GraphRef, list[str]] = {}
        changed = True
        while changed:
            changed = False
            for ref, graph in list(compiled.items()):
                absent = sorted(
                    str(sub)
                    for sub in graph.subgraph_refs()
                    if sub not in compiled and sub not in registered
                )
                if absent:
                    del compiled[ref]
                    dropped[ref] = absent
                    changed = True
        for ref, absent in dropped.items():
            if ref not in self._missing:  # retried on every load, reported once
                self._missing.add(ref)
                log.error("graph.load.missing_subgraph", graph=str(ref), missing=absent)
        self._missing -= set(compiled)
        return set(dropped)

    def _active_map(
        self,
        pointers: Sequence[ActiveVersion],
        graphs: Mapping[GraphRef, CompiledGraph],
        previous: Mapping[str, GraphRef],
    ) -> dict[str, GraphRef]:
        active: dict[str, GraphRef] = {}
        for pointer in pointers:
            ref = GraphRef(pointer.graph_id, pointer.version)
            graph = graphs.get(ref)
            if graph is not None and graph.is_root:
                active[pointer.graph_id] = ref
                continue
            earlier = previous.get(pointer.graph_id)
            pending = graph is None and ref not in self._broken and ref not in self._missing
            if pending and earlier is not None:
                # Not loaded yet (e.g. committed after this load read the rows): keep routing
                # on the version this process already had, until a later load has it.
                log.warning("graph.load.active_pending", graph=str(ref), keeps=str(earlier))
                active[pointer.graph_id] = earlier
                continue
            log.warning(
                "graph.load.active_unavailable",
                graph=str(ref),
                reason="not loaded" if graph is None else "not a root graph",
            )
        return active

    def _mark_broken(
        self, row: PublishedGraph, *, reason: str, codes: Sequence[str], first: str
    ) -> None:
        self._broken[_ref(row)] = row.checksum
        log.error(
            "graph.load.broken",
            graph=str(_ref(row)),
            status=row.status.value,
            reason=reason,
            codes=list(codes),
            first=first,
        )

    def _log(self, report: LoadReport, stored: _Stored) -> None:
        if not stored.refs:
            if not self._reported_empty:  # once, not on every poll
                log.warning("graph.load.empty", tenant_id=self._tenant_id, hint=SEED_HINT)
                self._reported_empty = True
            return
        self._reported_empty = False
        if report.added or report.broken or report.missing_subgraph:
            log.info(
                "graph.load.done",
                added=len(report.added),
                broken=len(report.broken),
                missing_subgraph=len(report.missing_subgraph),
                lint_drift=len(report.lint_drift),
                graphs=report.graphs,
                active=list(report.active),
            )


class GraphReloader:
    """The background reload loop of one process."""

    def __init__(
        self,
        loader: GraphCatalogLoader,
        notifier: GraphChangeNotifier,
        *,
        poll_interval_s: float,
    ) -> None:
        self._loader = loader
        self._notifier = notifier
        self._poll_interval_s = poll_interval_s

    async def run(self) -> None:
        """Reload after every announcement and at least every poll interval, until cancelled.
        Errors are logged and never end the loop: the next poll tries again."""
        while True:
            try:
                await self._notifier.wait(timeout_s=self._poll_interval_s)
                await self._loader.load()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # The reload is a cache refresh; a database or listener fault must not take
                # the process down. Closing the notifier makes the next wait reconnect.
                log.warning("graph.reload.failed", error=type(error).__name__, detail=str(error))
                await self._close_notifier()
                await asyncio.sleep(self._poll_interval_s)

    async def _close_notifier(self) -> None:
        try:
            await self._notifier.close()
        except Exception as error:
            # A listener that cannot even close is dropped; the next wait opens a new one.
            log.warning("graph.reload.close_failed", error=type(error).__name__)


def _ref(row: PublishedGraph) -> GraphRef:
    return GraphRef(row.graph_id, row.version)
