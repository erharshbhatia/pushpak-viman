"""Import graph directories into the database: the engineer path.

`plan_import(dir, env)` validates the directory with the full validator (subgraphs resolve
across its graph directories) and orders the valid graphs so subgraphs come before their
callers. `GraphImporter.apply(plan, ...)` then, per graph, in its own unit of work:
- `id@version` absent → insert a PUBLISHED row (spec, `tests.yaml` scenarios,
  `published_by = import:<actor>`) and an `IMPORTED` audit event;
- present with the same content → unchanged, nothing written. Content is compared by
  `spec_fingerprint` of both parsed specs (the stored checksum is only a fast path), so a row
  an older engine dumped without a since-added defaulted field still matches its file;
- present with different content → conflict, nothing written for that graph;
- with `activate`, a root graph without an active pointer gets one (`ACTIVATED` event), under
  the tenant's activation lock and only if no other active root declares one of its intents
  (otherwise the outcome reports the refusal and the import exits non-zero).

Import bypasses the scenario gate but never the validator. It is
idempotent: a second run changes nothing. One unit of work per graph, so a conflict or an
invalid graph costs only that graph, and a caller commits only after its subgraphs have.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from engine.application.builder.activation import (
    clash_refusal,
    intent_clashes,
    lock_active_set,
)
from engine.application.builder.announce import announce_change
from engine.domain.clock import Clock
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import GraphStatus, PublishedGraph
from engine.domain.ids import IdGenerator
from engine.domain.values import JsonValue
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.loader import load_graph_file
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.validation import GraphReport, validate_path
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.graph_notifier import GraphChangeNotifier
from engine.persistence.ports.results import Existing
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.graphs import published_graph, spec_fingerprint

TESTS_FILES = ("tests.yaml", "tests.yml")
MAX_ERRORS_SHOWN = 3


class ImportStatus(StrEnum):
    IMPORTED = "IMPORTED"
    UNCHANGED = "UNCHANGED"
    CONFLICT = "CONFLICT"
    """Stored under the same `id@version` with different content."""
    INVALID = "INVALID"
    """Validation errors, or an unreadable `tests.yaml`."""
    MISSING_DEPENDENCY = "MISSING_DEPENDENCY"
    """A subgraph it calls is neither stored nor imported by this run."""

    @property
    def is_failure(self) -> bool:
        return self not in (ImportStatus.IMPORTED, ImportStatus.UNCHANGED)


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportCandidate:
    """A valid graph directory, ready to import."""

    graph: CompiledGraph
    location: str
    scenarios: tuple[JsonValue, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportOutcome:
    location: str
    ref: str | None
    status: ImportStatus
    activated: bool = False
    activation_refused: bool = False
    """`--activate` was asked for and refused (an intent clash): the version is stored but
    routing does not offer it, so the import counts as failed."""
    detail: str = ""

    @property
    def is_failure(self) -> bool:
        return self.status.is_failure or self.activation_refused


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportPlan:
    candidates: tuple[ImportCandidate, ...] = ()
    """Valid graphs, subgraphs before their callers."""
    rejected: tuple[ImportOutcome, ...] = ()
    """Graphs that will not be imported (INVALID), with the reason."""

    @property
    def is_empty(self) -> bool:
        return not self.candidates and not self.rejected


@dataclass(frozen=True, slots=True, kw_only=True)
class ImportResult:
    outcomes: tuple[ImportOutcome, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not any(outcome.is_failure for outcome in self.outcomes)

    def count(self, status: ImportStatus) -> int:
        return sum(1 for outcome in self.outcomes if outcome.status is status)

    @property
    def activated(self) -> int:
        return sum(1 for outcome in self.outcomes if outcome.activated)


def plan_import(directory: Path, env: ValidationEnv) -> ImportPlan:
    """Validate `directory` (one graph directory, or a directory of them) for import."""
    candidates: list[ImportCandidate] = []
    rejected: list[ImportOutcome] = []
    for report in validate_path(directory, env):
        if not report.is_valid or report.graph is None:
            rejected.append(_invalid(report))
            continue
        scenarios = _scenarios(Path(report.location).parent)
        if isinstance(scenarios, str):
            ref = str(report.graph.ref)
            rejected.append(
                ImportOutcome(
                    location=report.location, ref=ref, status=ImportStatus.INVALID, detail=scenarios
                )
            )
            continue
        candidates.append(
            ImportCandidate(graph=report.graph, location=report.location, scenarios=scenarios)
        )
    return ImportPlan(candidates=tuple(_dependency_order(candidates)), rejected=tuple(rejected))


class GraphImporter:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        notifier: GraphChangeNotifier,
        tenant_id: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._notifier = notifier
        self._tenant_id = tenant_id

    async def apply(self, plan: ImportPlan, *, actor: str, activate: bool) -> ImportResult:
        """Import every candidate of `plan` (see the module docstring); announce the change
        to every process once, after the last commit, if anything was written."""
        outcomes: list[ImportOutcome] = list(plan.rejected)
        failed: set[GraphRef] = set()
        for candidate in plan.candidates:
            outcome = await self._import_one(
                candidate, actor=actor, activate=activate, failed=failed
            )
            if outcome.status.is_failure:
                failed.add(candidate.graph.ref)
            outcomes.append(outcome)
        if any(o.status is ImportStatus.IMPORTED or o.activated for o in outcomes):
            await announce_change(self._notifier)
        return ImportResult(outcomes=tuple(outcomes))

    async def _import_one(
        self, candidate: ImportCandidate, *, actor: str, activate: bool, failed: set[GraphRef]
    ) -> ImportOutcome:
        graph = candidate.graph
        by = f"import:{actor}"
        now = self._clock.now()
        row = published_graph(
            graph,
            tenant_id=self._tenant_id,
            now=now,
            published_by=by,
            scenarios=candidate.scenarios,
        )

        def outcome(
            status: ImportStatus,
            detail: str = "",
            *,
            activated: bool = False,
            refused: bool = False,
        ) -> ImportOutcome:
            return ImportOutcome(
                location=candidate.location,
                ref=str(graph.ref),
                status=status,
                activated=activated,
                activation_refused=refused,
                detail=detail,
            )

        async with self._uow_factory() as uow:
            missing = await self._missing_subgraphs(uow, graph, failed)
            if missing:
                return outcome(ImportStatus.MISSING_DEPENDENCY, "; ".join(missing))
            result = await uow.graphs.publish(row)
            stored = result.value
            notes: list[str] = []
            if isinstance(result, Existing):
                if not _same_content(stored, row.checksum, graph.spec):
                    return outcome(ImportStatus.CONFLICT, _conflict(stored, row.checksum))
                if stored.scenarios != row.scenarios:
                    notes.append("stored scenarios differ from tests.yaml (kept the stored ones)")
            else:
                await self._event(uow, graph, GraphEventKind.IMPORTED, by=by, checksum=row.checksum)
            activation = _Activation()
            if activate and graph.is_root:
                activation = await self._activate_if_unset(uow, graph, stored.status, by=by)
                notes.extend([activation.note] if activation.note else [])
            await uow.commit()
        status = ImportStatus.UNCHANGED if isinstance(result, Existing) else ImportStatus.IMPORTED
        return outcome(
            status,
            "; ".join(notes),
            activated=activation.activated,
            refused=activation.refused,
        )

    async def _missing_subgraphs(
        self, uow: UnitOfWork, graph: CompiledGraph, failed: set[GraphRef]
    ) -> list[str]:
        """Why each subgraph `graph` calls is unavailable (empty: all are stored)."""
        missing: list[str] = []
        for ref in sorted(graph.subgraph_refs()):
            if ref in failed:
                missing.append(f"calls {ref}, which did not import in this run")
            elif await uow.graphs.get(self._tenant_id, ref.id, ref.version) is None:
                missing.append(f"calls {ref}, which is not stored")
        return missing

    async def _activate_if_unset(
        self, uow: UnitOfWork, graph: CompiledGraph, status: GraphStatus, *, by: str
    ) -> "_Activation":
        if status is GraphStatus.RETIRED:
            return _Activation(note="not activated: this version is retired")
        # The lock first: the pointer and the intents read next cannot change until commit.
        locked = await lock_active_set(uow, self._tenant_id)
        if locked is not None:
            return _Activation(note=f"not activated: {locked.reason}", refused=True)
        if await uow.active_graphs.get(self._tenant_id, graph.id) is not None:
            return _Activation()
        intents = [intent.id for intent in graph.spec.intents or ()]
        clashes = await intent_clashes(uow, self._tenant_id, graph_id=graph.id, intents=intents)
        if clashes:
            refused = clash_refusal(str(graph.ref), clashes)
            return _Activation(note=f"not activated: {refused.reason}", refused=True)
        try:
            await uow.active_graphs.set(
                self._tenant_id, graph.id, graph.version, now=self._clock.now(), by=by
            )
        except ConcurrencyConflict:
            return _Activation(note="not activated: this version was retired meanwhile")
        await self._event(uow, graph, GraphEventKind.ACTIVATED, by=by, previous=None)
        return _Activation(activated=True)

    async def _event(
        self,
        uow: UnitOfWork,
        graph: CompiledGraph,
        kind: GraphEventKind,
        *,
        by: str,
        **details: JsonValue,
    ) -> None:
        await uow.graph_events.append(
            GraphEvent(
                event_id=self._ids.new(),
                tenant_id=self._tenant_id,
                graph_id=graph.id,
                version=graph.version,
                kind=kind,
                actor=by,
                at=self._clock.now(),
                details=details,
            )
        )


@dataclass(frozen=True, slots=True)
class _Activation:
    activated: bool = False
    note: str = ""
    refused: bool = False


def _same_content(stored: PublishedGraph, checksum: str, spec: GraphSpec) -> bool:
    """Whether the stored row holds the file's graph: equal checksums, or else equal
    `spec_fingerprint`s of both parsed specs (a row an older engine dumped differently)."""
    if stored.checksum == checksum:
        return True
    parsed = parse_graph_spec(stored.spec, SourceMap.empty("db"))
    return not isinstance(parsed, list) and spec_fingerprint(parsed) == spec_fingerprint(spec)


def _invalid(report: GraphReport) -> ImportOutcome:
    shown = [d.render() for d in report.errors[:MAX_ERRORS_SHOWN]]
    more = len(report.errors) - len(shown)
    detail = "\n".join([*shown, *([f"... and {more} more"] if more > 0 else [])])
    return ImportOutcome(
        location=report.location,
        ref=str(report.graph.ref) if report.graph is not None else None,
        status=ImportStatus.INVALID,
        detail=detail or "not a valid graph",
    )


def _scenarios(graph_dir: Path) -> tuple[JsonValue, ...] | str:
    """The `scenarios` list of the directory's `tests.yaml` (empty without one), or why it
    cannot be read. Scenario syntax is the simulator's to check (`ScenarioChecker`)."""
    path = next((graph_dir / n for n in TESTS_FILES if (graph_dir / n).is_file()), None)
    if path is None:
        return ()
    document = load_graph_file(path)
    if isinstance(document, list):
        return f"{path}: {document[0].message}"
    scenarios = document.data.get("scenarios", [])
    if not isinstance(scenarios, list):
        return f"{path}: `scenarios` must be a list"
    return tuple(_json(item) for item in scenarios)


def _json(value: object) -> JsonValue:
    """Loaded YAML data (dicts, lists, scalars from `load_graph_file`) as a `JsonValue`."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, list):
        return [_json(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json(item) for key, item in value.items()}
    raise TypeError(f"unexpected value of type {type(value).__name__} in tests.yaml")


def _dependency_order(candidates: Sequence[ImportCandidate]) -> list[ImportCandidate]:
    """Subgraphs before their callers; otherwise by `id@version` (deterministic)."""
    pending = {c.graph.ref: c for c in sorted(candidates, key=lambda c: c.graph.ref)}
    ordered: list[ImportCandidate] = []
    while pending:
        ready = [
            ref
            for ref, c in pending.items()
            if not any(dep in pending for dep in c.graph.subgraph_refs())
        ]
        # A cycle cannot pass validation; if one ever did, import the rest in ref order and
        # let the missing-dependency check report it.
        for ref in ready or [next(iter(pending))]:
            ordered.append(pending.pop(ref))
    return ordered


def _conflict(stored: PublishedGraph, imported: str) -> str:
    detail = (
        f"stored with different content (checksum {stored.checksum[:12]}, file "
        f"{imported[:12]}); published versions are immutable: bump graph.version to import "
        "this content"
    )
    if isinstance(parse_graph_spec(stored.spec, SourceMap.empty("db")), list):
        # Rows written at traversal start by an older engine lack every node's own fields.
        detail += (
            ". The stored spec does not parse: an older engine that dropped node fields wrote it "
            f"(published by {stored.published_by})"
        )
    return detail
