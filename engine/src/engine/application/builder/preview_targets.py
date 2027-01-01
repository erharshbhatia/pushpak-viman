"""What a preview's world holds, read from the live store. Read-only.

`PreviewPlanner.plan` turns a request into a `PlannedWorld` inside the caller's unit of work:
1. **The target.** A draft is copied at its current revision (a given `revision` must be the
   current one, else 409) and validated for `local`. Only blocking errors refuse it
   (`preview_errors.py`): the others are carried on the session as warnings and
   the traversal stops at the broken node. It is installed as
   `install_version_for(kind, base_version, next_version)`. A stored
   version (PUBLISHED or RETIRED) is taken as stored, not re-validated (the tolerant load);
   a RETIRED one is copied into the world as PUBLISHED.
2. **A root target** runs among the live active roots: its own graph id points at the
   installed version, and an active root that declares one of its intents is left out
   (`leave_out_clashes`), with a note.
3. **A subgraph target** runs through the generated harness root (`preview_harness.py`),
   the only active root of its world, with the author's `inputs`; or, with `via`, through a
   stored caller that pins the target's world version.
4. **The graphs** are collected with `collect_world`, as a scenario check does, plus the
   settings-pinned special graphs; a ref that is not stored refuses the preview.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

from engine.application.builder.activation import declared_intents
from engine.application.builder.checks import draft_checksum, install_version_for
from engine.application.builder.fixtures import stored_inline_fixture
from engine.application.builder.ports import FixtureOption, InlineFixture
from engine.application.builder.preview_errors import blocking_errors
from engine.application.builder.preview_harness import (
    HARNESS_INTENT,
    harness_document,
    harness_ref,
)
from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.application.builder.validation import CandidateValidator
from engine.application.builder.world import (
    collect_world,
    leave_out_clashes,
    live_active,
    subgraph_refs,
)
from engine.domain.graph_record import GraphKindName, GraphStatus, PublishedGraph
from engine.domain.preview import (
    DraftTarget,
    PreviewTarget,
    TargetKind,
    TargetSnapshot,
    TestChatMode,
)
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.diagnostics import Diagnostic
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.subgraphs import MappingSubgraphResolver, SubgraphSummary
from engine.graph.tools import TargetEnvironment
from engine.graph.validation import validate_spec
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.graphs import published_graph, spec_checksum, spec_document

PREVIEW_PUBLISHER = "preview"
"""`published_by` of the rows a preview world stores that are not live rows."""
PREVIEW_TARGET = TargetEnvironment.LOCAL
"""A preview world runs on mock systems, so a draft must validate for `local`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewRequest:
    target: PreviewTarget
    mode: TestChatMode = TestChatMode.PREVIEW
    channel: str = "web"
    fixture: str | None = None
    user_key: str | None = None
    start_intent: str | None = None
    inputs: Mapping[str, JsonValue] = field(default_factory=dict)
    """SUBGRAPH targets run through the harness root: values for `interface.inputs`."""
    via: str | None = None
    """SUBGRAPH targets: run through this stored caller (`id@version`) instead."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PlannedWorld:
    snapshot: TargetSnapshot
    rows: tuple[PublishedGraph, ...]
    active: Mapping[str, int]
    notes: tuple[str, ...] = ()
    start_intent: str | None = None
    via: str | None = None
    harness: str | None = None
    draft_errors: tuple[Diagnostic, ...] = ()
    inline_fixture: InlineFixture | None = None
    """A DRAFT target's validation errors that do not block a preview."""


@dataclass(frozen=True, slots=True, kw_only=True)
class _Target:
    snapshot: TargetSnapshot
    row: PublishedGraph
    """The target as its world stores it (PUBLISHED, at the installed version)."""
    spec: GraphSpec
    errors: tuple[Diagnostic, ...] = ()
    """A DRAFT target's non-blocking validation errors."""


class PreviewPlanner:
    def __init__(
        self,
        *,
        validator: CandidateValidator,
        tenant_id: str,
        pinned: Sequence[GraphRef] = (),
    ) -> None:
        self._validator = validator
        self._tenant_id = tenant_id
        self._pinned = tuple(pinned)
        """The graphs the conversation layer starts by ref (emergency, handoff settings)."""

    async def plan(
        self, uow: UnitOfWork, request: PreviewRequest, *, now: datetime
    ) -> PlannedWorld | Missing | Conflict | Refused:
        target = await self._target(uow, request.target, now=now)
        if not isinstance(target, _Target):
            return target
        if target.snapshot.graph_kind is GraphKindName.ROOT:
            if request.inputs or request.via is not None:
                return Refused(
                    "`inputs` and `via` are for subgraph targets; a root graph is reached "
                    "through routing (use `start`)",
                    RefusalCode.NOT_PREVIEWABLE,
                )
            return await self._root_world(uow, request, target)
        if request.via is not None:
            return await self._via_world(uow, request, target, request.via)
        return await self._harness_world(uow, request, target, now=now)

    async def stored_options(self, uow: UnitOfWork) -> tuple[FixtureOption, ...]:
        options: list[FixtureOption] = []
        page = await uow.test_fixtures.list_for(self._tenant_id, limit=100)
        while True:
            options.extend(
                FixtureOption(id=row.id, title=row.id, tools=row.covers) for row in page.items
            )
            if page.next_cursor is None:
                return tuple(options)
            page = await uow.test_fixtures.list_for(
                self._tenant_id, limit=100, after=page.next_cursor
            )

    async def fixture(self, uow: UnitOfWork, fixture_id: str | None) -> InlineFixture | None:
        if fixture_id is None:
            return None
        return await stored_inline_fixture(uow, self._tenant_id, fixture_id)

    # --- the target -------------------------------------------------------------------------

    async def _target(
        self, uow: UnitOfWork, target: PreviewTarget, *, now: datetime
    ) -> _Target | Missing | Conflict | Refused:
        if isinstance(target, DraftTarget):
            return await self._draft(uow, target, now=now)
        row = await uow.graphs.get(self._tenant_id, target.graph_id, target.version)
        if row is None:
            return Missing(f"{target.graph_id}@{target.version} is not stored")
        spec = _parsed(row.spec, row.version)
        if isinstance(spec, Refused):
            return spec
        snapshot = TargetSnapshot(
            kind=TargetKind.VERSION,
            graph_id=row.graph_id,
            graph_kind=row.kind,
            installed_version=row.version,
            version=row.version,
            retired=row.status is GraphStatus.RETIRED,
            checksum=row.checksum,
        )
        stored = replace(row, status=GraphStatus.PUBLISHED, retired_at=None, retired_by=None)
        return _Target(snapshot=snapshot, row=stored, spec=spec)

    async def _draft(
        self, uow: UnitOfWork, target: DraftTarget, *, now: datetime
    ) -> _Target | Missing | Conflict | Refused:
        draft = await uow.graph_drafts.get(self._tenant_id, target.graph_id)
        if draft is None:
            return Missing(f"{target.graph_id} has no draft")
        if target.revision is not None and target.revision != draft.revision:
            return Conflict(
                f"the draft of {target.graph_id} is at revision {draft.revision}, not "
                f"{target.revision}; preview the current revision"
            )
        report = await self._validator.validate(
            uow, draft.spec, target=PREVIEW_TARGET, graph_id=draft.graph_id, kind=draft.kind
        )
        blocking = blocking_errors(report.errors)
        if report.graph is None or blocking:
            # Only these refuse; any other error stops the run at its node.
            first = (blocking or report.errors or (None,))[0]
            detail = f": {first.yaml_path}: {first.message}" if first is not None else ""
            return Refused(
                f"the draft of {target.graph_id} cannot be previewed{detail} (it does not "
                "parse or compile, has no way in, or breaks write safety); fix that first",
                RefusalCode.INVALID,
                blocking or report.errors,
            )
        next_version = await uow.graphs.next_version(self._tenant_id, draft.graph_id)
        install = install_version_for(draft.kind, draft.base_version, next_version)
        spec = _parsed(draft.spec, install)
        if isinstance(spec, Refused):
            return spec
        document = spec_document(spec)
        row = PublishedGraph(
            tenant_id=self._tenant_id,
            graph_id=draft.graph_id,
            version=install,
            kind=draft.kind,
            status=GraphStatus.PUBLISHED,
            checksum=spec_checksum(document),
            spec=document,
            published_at=now,
            published_by=PREVIEW_PUBLISHER,
            scenarios=draft.scenarios,
        )
        snapshot = TargetSnapshot(
            kind=TargetKind.DRAFT,
            graph_id=draft.graph_id,
            graph_kind=draft.kind,
            installed_version=install,
            revision=draft.revision,
            candidate_checksum=draft_checksum(draft),
            base_version=draft.base_version,
        )
        return _Target(snapshot=snapshot, row=row, spec=spec, errors=report.errors)

    # --- the world --------------------------------------------------------------------------

    async def _root_world(
        self, uow: UnitOfWork, request: PreviewRequest, target: _Target
    ) -> PlannedWorld | Refused:
        graph_id = target.snapshot.graph_id
        intents = declared_intents(target.row.spec)
        if request.start_intent is not None and request.start_intent not in intents:
            return Refused(
                f"{target.snapshot.installed_as} does not serve the intent "
                f"{request.start_intent!r} (it serves {', '.join(intents) or 'none'})",
                RefusalCode.NOT_PREVIEWABLE,
            )
        live = await live_active(uow, self._tenant_id)
        others = {gid: v for gid, v in live.items() if gid != graph_id}
        pointers = await leave_out_clashes(
            uow, self._tenant_id, active=others, target=graph_id, intents=intents
        )
        active = {**pointers.active, graph_id: target.snapshot.installed_version}
        notes = list(pointers.notes)
        if target.snapshot.retired:
            notes.append(
                f"{target.snapshot.installed_as} is RETIRED; this world runs a PUBLISHED copy "
                "(the live version stays retired)"
            )
        return await self._planned(
            uow,
            target,
            active=active,
            seeds=subgraph_refs(target.row.spec),
            extra=(),
            notes=notes,
            start_intent=request.start_intent,
        )

    async def _via_world(
        self, uow: UnitOfWork, request: PreviewRequest, target: _Target, via: str
    ) -> PlannedWorld | Refused:
        caller = GraphRef.parse(via)
        row = await uow.graphs.get(self._tenant_id, caller.id, caller.version) if caller else None
        if caller is None or row is None or row.kind is not GraphKindName.ROOT:
            return Refused(
                f"{via!r} is not a stored root graph version", RefusalCode.NOT_PREVIEWABLE
            )
        if row.status is GraphStatus.RETIRED:
            return Refused(
                f"{via} is retired; pick a published caller", RefusalCode.NOT_PREVIEWABLE
            )
        installed = GraphRef(target.snapshot.graph_id, target.snapshot.installed_version)
        if installed not in subgraph_refs(row.spec):
            return Refused(
                f"{via} does not pin {installed}; pick a caller that pins the version this "
                "world runs (a draft stands in for its base version)",
                RefusalCode.NOT_PREVIEWABLE,
            )
        intents = declared_intents(row.spec)
        start = request.start_intent or (intents[0] if intents else None)
        if start is not None and start not in intents:
            return Refused(
                f"{via} does not serve the intent {start!r}", RefusalCode.NOT_PREVIEWABLE
            )
        live = await live_active(uow, self._tenant_id)
        others = {gid: v for gid, v in live.items() if gid != caller.id}
        pointers = await leave_out_clashes(
            uow, self._tenant_id, active=others, target=caller.id, intents=intents
        )
        return await self._planned(
            uow,
            target,
            active={**pointers.active, caller.id: caller.version},
            seeds=subgraph_refs(target.row.spec),
            extra=(),
            notes=list(pointers.notes),
            start_intent=start,
            via=str(caller),
        )

    async def _harness_world(
        self, uow: UnitOfWork, request: PreviewRequest, target: _Target, *, now: datetime
    ) -> PlannedWorld | Refused:
        installed = GraphRef(target.snapshot.graph_id, target.snapshot.installed_version)
        harness = await self._harness_row(target, installed, request.inputs, now=now)
        if isinstance(harness, Refused):
            return harness
        start = request.start_intent or HARNESS_INTENT
        if start != HARNESS_INTENT:
            return Refused(
                f"a subgraph preview starts with {HARNESS_INTENT}, not {start!r}",
                RefusalCode.NOT_PREVIEWABLE,
            )
        ref = harness_ref()
        return await self._planned(
            uow,
            target,
            active={ref.id: ref.version},
            seeds=subgraph_refs(target.row.spec),
            extra=(harness,),
            notes=[f"{installed} runs through the generated harness root {ref}"],
            start_intent=start,
            harness=str(ref),
        )

    async def _harness_row(
        self,
        target: _Target,
        installed: GraphRef,
        inputs: Mapping[str, JsonValue],
        *,
        now: datetime,
    ) -> PublishedGraph | Refused:
        document = harness_document(target.spec, installed, inputs)
        if isinstance(document, Refused):
            return document
        parsed = parse_graph_spec(document, SourceMap.empty("preview-harness"))
        if isinstance(parsed, list):
            return _harness_invalid(f"{parsed[0].yaml_path}: {parsed[0].message}")
        resolver = MappingSubgraphResolver({str(installed): SubgraphSummary.of(target.spec)})
        env = replace(self._validator.env, target=PREVIEW_TARGET)
        compiled, diagnostics = validate_spec(parsed, env, subgraphs=resolver)
        errors = [d for d in diagnostics if d.is_error]
        if errors or compiled.issues:
            first = errors[0] if errors else None
            detail = f"{first.yaml_path}: {first.message}" if first else "it does not compile"
            return _harness_invalid(detail, tuple(errors))
        return published_graph(
            compiled, tenant_id=self._tenant_id, now=now, published_by=PREVIEW_PUBLISHER
        )

    async def _planned(
        self,
        uow: UnitOfWork,
        target: _Target,
        *,
        active: Mapping[str, int],
        seeds: frozenset[GraphRef],
        extra: tuple[PublishedGraph, ...],
        notes: list[str],
        start_intent: str | None,
        via: str | None = None,
        harness: str | None = None,
    ) -> PlannedWorld | Refused:
        own = GraphRef(target.row.graph_id, target.row.version)
        provided = {own, *(GraphRef(row.graph_id, row.version) for row in extra)}
        pinned = [ref for ref in self._pinned if ref.id != own.id]
        collected = await collect_world(
            uow,
            self._tenant_id,
            active={gid: v for gid, v in active.items() if GraphRef(gid, v) not in provided},
            pinned=pinned,
            seeds=seeds,
            provided=provided,
        )
        # As in a check world: a missing pinned graph is noted (the world runs without it);
        # a missing subgraph makes its caller fail to load, which refuses the world.
        missing = [
            f"{ref} is not stored: a graph that calls it cannot load in this world"
            for ref in collected.missing
        ]
        return PlannedWorld(
            snapshot=target.snapshot,
            rows=(*collected.rows, target.row, *extra),
            active=dict(active),
            notes=(*_error_note(target), *notes, *missing),
            draft_errors=target.errors,
            start_intent=start_intent,
            via=via,
            harness=harness,
        )


def _error_note(target: _Target) -> tuple[str, ...]:
    if not target.errors:
        return ()
    count = len(target.errors)
    codes = ", ".join(sorted({error.code for error in target.errors}))
    return (
        f"the draft has {count} validation error{'s' if count != 1 else ''} ({codes}): the "
        "preview runs what works and stops at the broken step; publishing still needs 0 "
        "errors",
    )


def _parsed(document: Mapping[str, JsonValue], version: int) -> GraphSpec | Refused:
    header = document.get("graph")
    data = dict(document)
    if isinstance(header, dict):
        data["graph"] = {**header, "version": version}
    parsed = parse_graph_spec(data, SourceMap.empty("preview"))
    if isinstance(parsed, list):
        return Refused(
            f"the target does not parse: {parsed[0].yaml_path}: {parsed[0].message}",
            RefusalCode.NOT_PREVIEWABLE,
        )
    return parsed


def _harness_invalid(detail: str, errors: tuple[Diagnostic, ...] = ()) -> Refused:
    return Refused(
        f"the harness root for this subgraph does not validate ({detail})",
        RefusalCode.NOT_PREVIEWABLE,
        errors,
    )
