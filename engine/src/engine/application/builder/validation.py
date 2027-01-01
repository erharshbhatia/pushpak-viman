"""Validating a candidate graph before it is published (the publish gate and `/validate`).

A candidate is a draft (or an unsaved document) judged as the version it would become:
`graph_id@next_version`. On top of the file validator (`validate_spec`, V001-V018, for the
target environment) it gets the cross-graph checks only the database knows:
- subgraph references resolve against every graph this process's registry holds (a caller
  pinning `graph_id@base_version` resolves as it does today) plus the candidate itself. The
  registry may lag the database (another process published a subgraph a moment ago), so with
  a `refresher` the validator reloads once before resolving a subgraph it does not hold;
- B001: the document's `graph.id` and `graph.kind` match the draft and the stored versions;
- B002 (warning): a root graph declares an intent that another graph's active version serves,
  read from the database. Publishing without activation is allowed; activating it (publish
  with `activate`, `activate`, import `--activate`) is refused under the tenant's activation
  lock (`activation.py`), which is the authority;
- B003: no `SUBGRAPH` node pins a RETIRED version (retired versions only finish traversals
  already pinned to them).

Scenario syntax is the scenario checker's. Nothing here writes.
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace

from engine.application.builder.activation import intent_clashes
from engine.application.builder.field_checks import FIELD, check_expression, check_template
from engine.application.builder.results import Missing
from engine.domain.graph_record import GraphKindName, GraphStatus
from engine.domain.values import JsonValue
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.diagnostics import (
    Diagnostic,
    DiagnosticFactory,
    Severity,
    has_errors,
    sort_diagnostics,
)
from engine.graph.linter.context import ValidationEnv
from engine.graph.positions import SourceMap, YamlPath
from engine.graph.registry import GraphRegistry
from engine.graph.spec.common import CelSource
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.subgraphs import MappingSubgraphResolver, SubgraphSummary
from engine.graph.tools import TargetEnvironment
from engine.graph.validation import validate_spec
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.runtime.graphs import GraphRefresher

IDENTITY = "B001"
INTENT_CLASH = "B002"
RETIRED_SUBGRAPH = "B003"


@dataclass(frozen=True, slots=True, kw_only=True)
class ValidationReport:
    target: TargetEnvironment
    candidate: str | None
    """The `id@version` the document was judged as (None when `graph` is unreadable)."""
    diagnostics: tuple[Diagnostic, ...] = ()
    graph: CompiledGraph | None = None
    """The compiled candidate when it parsed and compiled (what a publish stores)."""

    @property
    def is_valid(self) -> bool:
        return self.graph is not None and not has_errors(self.diagnostics)

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.is_error)

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if not d.is_error)


class CandidateValidator:
    """Validates one candidate inside the caller's unit of work (the publish gate reuses it
    in its own transaction)."""

    def __init__(
        self,
        *,
        registry: GraphRegistry,
        env: ValidationEnv,
        tenant_id: str,
        refresher: GraphRefresher | None = None,
    ) -> None:
        self._registry = registry
        self._env = env
        self._tenant_id = tenant_id
        self._refresher = refresher

    @property
    def tenant_id(self) -> str:
        return self._tenant_id

    @property
    def env(self) -> ValidationEnv:
        return self._env

    async def validate(
        self,
        uow: UnitOfWork,
        document: Mapping[str, JsonValue],
        *,
        target: TargetEnvironment,
        graph_id: str | None = None,
        kind: GraphKindName | None = None,
        version: int | None = None,
    ) -> ValidationReport:
        """Judge `document` as `graph_id@version` (defaults: its own `graph.id`, and the next
        version of that graph id). `graph_id`/`kind` are the draft's, when there is one."""
        header = document.get("graph")
        own_id = header.get("id") if isinstance(header, dict) else None
        subject = graph_id or (own_id if isinstance(own_id, str) else None)
        if subject is not None and version is None:
            version = await uow.graphs.next_version(self._tenant_id, subject)
        data = _as_version(document, version)
        source = SourceMap.empty(f"draft:{subject}" if subject else "<document>")
        parsed = parse_graph_spec(data, source)
        if isinstance(parsed, list):
            return ValidationReport(
                target=target,
                candidate=_ref_text(subject, version),
                diagnostics=tuple(sort_diagnostics(parsed)),
            )
        await self._refresh_for(parsed)
        resolver = self._resolver(parsed)
        env = replace(self._env, target=target)
        compiled, diagnostics = validate_spec(parsed, env, subgraphs=resolver, source=source)
        factory = DiagnosticFactory(source)
        found = [
            *diagnostics,
            *await self._identity(uow, parsed, factory, graph_id=graph_id, kind=kind),
            *await self._intent_clashes(uow, parsed, factory),
            *await self._retired_subgraphs(uow, parsed, factory),
        ]
        return ValidationReport(
            target=target,
            candidate=parsed.ref,
            diagnostics=tuple(sort_diagnostics(found)),
            graph=None if compiled.issues else compiled,
        )

    async def _refresh_for(self, candidate: GraphSpec) -> None:
        """Reload once if the candidate calls a subgraph version the registry lacks."""
        if self._refresher is None:
            return
        for node in candidate.nodes.values():
            site = node.subgraph_ref()
            ref = GraphRef.parse(site.ref) if site is not None else None
            if ref is not None and ref not in self._registry:
                await self._refresher.refresh()
                return

    def _resolver(self, candidate: GraphSpec) -> MappingSubgraphResolver:
        resolver = MappingSubgraphResolver(
            {str(graph.ref): SubgraphSummary.of(graph.spec) for graph in self._registry}
        )
        resolver.add(SubgraphSummary.of(candidate))
        return resolver

    async def _identity(
        self,
        uow: UnitOfWork,
        spec: GraphSpec,
        factory: DiagnosticFactory,
        *,
        graph_id: str | None,
        kind: GraphKindName | None,
    ) -> list[Diagnostic]:
        found: list[Diagnostic] = []
        spec_kind = GraphKindName(spec.graph.kind.value)
        if graph_id is not None and spec.graph.id != graph_id:
            found.append(
                factory.at(
                    IDENTITY,
                    ("graph", "id"),
                    f"graph.id is '{spec.graph.id}' but this is the draft of '{graph_id}'",
                    hint=f"set graph.id to '{graph_id}'",
                )
            )
        if kind is not None and spec_kind is not kind:
            found.append(
                factory.at(
                    IDENTITY,
                    ("graph", "kind"),
                    f"graph.kind is {spec_kind.value} but the draft is a {kind.value} draft",
                )
            )
        stored = await uow.graphs.list_versions(self._tenant_id, spec.graph.id, limit=1)
        if stored.items and stored.items[0].kind is not spec_kind:
            found.append(
                factory.at(
                    IDENTITY,
                    ("graph", "kind"),
                    f"{spec.graph.id} is stored as a {stored.items[0].kind.value} graph; "
                    "a graph id keeps its kind",
                    hint="use a new graph id for a graph of another kind",
                )
            )
        return found

    async def _intent_clashes(
        self, uow: UnitOfWork, spec: GraphSpec, factory: DiagnosticFactory
    ) -> list[Diagnostic]:
        if not spec.is_root or not spec.intents:
            return []
        clashes = {
            clash.intent: clash
            for clash in await intent_clashes(
                uow,
                self._tenant_id,
                graph_id=spec.graph.id,
                intents=[intent.id for intent in spec.intents],
            )
        }
        return [
            factory.at(
                INTENT_CLASH,
                ("intents", index, "id"),
                f"{clashes[intent.id].render()}; this version can be published but not "
                "activated while that version is active",
                severity=Severity.WARNING,
                hint=f"rename the intent, or first activate a version of "
                f"{clashes[intent.id].served_by.partition('@')[0]} without it",
            )
            for index, intent in enumerate(spec.intents)
            if intent.id in clashes
        ]

    async def _retired_subgraphs(
        self, uow: UnitOfWork, spec: GraphSpec, factory: DiagnosticFactory
    ) -> list[Diagnostic]:
        found: list[Diagnostic] = []
        for node_id, node in spec.nodes.items():
            site = node.subgraph_ref()
            ref = GraphRef.parse(site.ref) if site is not None else None
            if site is None or ref is None:
                continue
            row = await uow.graphs.get(self._tenant_id, ref.id, ref.version)
            if row is not None and row.status is GraphStatus.RETIRED:
                path: YamlPath = ("nodes", node_id, *site.path)
                found.append(
                    factory.at(
                        RETIRED_SUBGRAPH,
                        path,
                        f"'{ref}' is retired; new versions cannot pin it",
                        hint=f"pin a published version of {ref.id}",
                    )
                )
        return found


class ValidationService:
    """`POST /drafts/{id}/validate` and `POST /validate`."""

    def __init__(self, *, uow_factory: UnitOfWorkFactory, validator: CandidateValidator) -> None:
        self._uow_factory = uow_factory
        self._validator = validator

    @property
    def validator(self) -> CandidateValidator:
        return self._validator

    async def validate_draft(
        self, graph_id: str, *, target: TargetEnvironment
    ) -> ValidationReport | Missing:
        """Diagnostics of the stored draft of `graph_id`, judged as its next version."""
        async with self._uow_factory() as uow:
            draft = await uow.graph_drafts.get(self._validator.tenant_id, graph_id)
            if draft is None:
                return Missing(f"{graph_id} has no draft")
            return await self._validator.validate(
                uow, draft.spec, target=target, graph_id=graph_id, kind=draft.kind
            )

    async def validate_document(
        self, document: Mapping[str, JsonValue], *, target: TargetEnvironment
    ) -> ValidationReport:
        """Diagnostics of an unsaved document, judged as the next version of its `graph.id`."""
        async with self._uow_factory() as uow:
            return await self._validator.validate(uow, document, target=target)

    def validate_expression(
        self,
        source: CelSource,
        *,
        document: Mapping[str, JsonValue] | None = None,
        local_names: frozenset[str] = frozenset(),
        yaml_path: str = FIELD,
    ) -> tuple[Diagnostic, ...]:
        """One guard or value as the user types it (see `field_checks.check_expression`)."""
        return check_expression(
            source,
            self._validator.env,
            document=document,
            local_names=local_names,
            yaml_path=yaml_path,
        )

    def validate_template(
        self,
        text: str,
        *,
        document: Mapping[str, JsonValue] | None = None,
        local_names: frozenset[str] = frozenset(),
        yaml_path: str = FIELD,
    ) -> tuple[Diagnostic, ...]:
        """One response template as the user types it (`field_checks.check_template`)."""
        return check_template(
            text,
            self._validator.env,
            document=document,
            local_names=local_names,
            yaml_path=yaml_path,
        )


def _as_version(document: Mapping[str, JsonValue], version: int | None) -> dict[str, JsonValue]:
    """`document` with `graph.version` set to `version` (unchanged when it has no readable
    `graph` section: parsing reports that)."""
    data = dict(document)
    header = data.get("graph")
    if version is not None and isinstance(header, dict):
        data["graph"] = {**header, "version": version}
    return data


def _ref_text(graph_id: str | None, version: int | None) -> str | None:
    if graph_id is None:
        return None
    return f"{graph_id}@{version}" if version is not None else graph_id
