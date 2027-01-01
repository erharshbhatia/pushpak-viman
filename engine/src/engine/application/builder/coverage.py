"""Read planned routes and observed coverage of the exact draft or stored version."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from engine.application.builder.fixtures import draft_check_checksum
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.application.builder.world import PAGE_SIZE, collect_world
from engine.domain.coverage import CoverageCriterion, CoveragePath, CoverageSummary
from engine.domain.graph_check import CheckRun, CheckRunId
from engine.domain.graph_event import GraphEventKind
from engine.domain.values import JsonValue
from engine.expr.port import ExpressionEngine
from engine.graph.analysis.paths import DEFAULT_MAX_PATHS, coverage_inventory, plan_paths
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.compiler import CompileEnv, compile_graph
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import parse_graph_spec
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory


@dataclass(frozen=True, slots=True)
class CoverageWorld:
    graph: CompiledGraph
    subgraphs: Mapping[GraphRef, CompiledGraph]
    expressions: ExpressionEngine


class CoverageService:
    def __init__(self, uow_factory: UnitOfWorkFactory, tenant_id: str, env: CompileEnv) -> None:
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id
        self._env = env

    async def paths(
        self,
        graph_id: str,
        criterion: CoverageCriterion = CoverageCriterion.EDGES,
        *,
        k: int = 1,
        max_paths: int = DEFAULT_MAX_PATHS,
    ) -> tuple[list[CoveragePath], bool] | Missing | Refused:
        async with self._uow_factory() as uow:
            draft = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if draft is None:
                return Missing(f"{graph_id} has no draft")
            world = await self.world(uow, draft.spec)
        if isinstance(world, Refused):
            return world
        return plan_paths(
            world.graph, criterion, k=k, max_paths=max_paths, subgraphs=world.subgraphs
        )

    async def draft_coverage(self, graph_id: str) -> CoverageSummary | Missing | Refused:
        async with self._uow_factory() as uow:
            draft = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if draft is None:
                return Missing(f"{graph_id} has no draft")
            world = await self.world(uow, draft.spec)
            run = await uow.graph_check_runs.latest_for(
                self._tenant_id,
                graph_id,
                draft_revision=draft.revision,
                candidate_checksum=await draft_check_checksum(uow, draft),
                kind=None,
            )
        return world if isinstance(world, Refused) else report_coverage(world, _report(run))

    async def version_coverage(
        self, graph_id: str, version: int
    ) -> CoverageSummary | Missing | Refused:
        async with self._uow_factory() as uow:
            row = await uow.graphs.get(self._tenant_id, graph_id, version)
            if row is None:
                return Missing(f"{graph_id}@{version} was not found")
            world = await self.world(uow, row.spec)
            run = await self._published_check(uow, graph_id, version)
        return world if isinstance(world, Refused) else report_coverage(world, _report(run))

    async def world(
        self, uow: UnitOfWork, spec: Mapping[str, JsonValue]
    ) -> CoverageWorld | Refused:
        source = SourceMap.empty("coverage")
        parsed = parse_graph_spec(spec, source)
        if isinstance(parsed, list):
            return Refused("the graph does not parse", RefusalCode.INVALID, tuple(parsed))
        graph = compile_graph(parsed, self._env, source)
        rows = await collect_world(
            uow, self._tenant_id, active={}, seeds=graph.subgraph_refs(), provided={graph.ref}
        )
        dependencies = {}
        for row in rows.rows:
            child = parse_graph_spec(row.spec, source)
            if not isinstance(child, list):
                dependencies[GraphRef(row.graph_id, row.version)] = compile_graph(child, self._env)
        return CoverageWorld(graph, dependencies, self._env.expressions)

    async def _published_check(
        self, uow: UnitOfWork, graph_id: str, version: int
    ) -> CheckRun | None:
        after: Cursor | None = None
        while True:
            page = await uow.graph_events.list_for(
                self._tenant_id, graph_id, limit=PAGE_SIZE, after=after
            )
            for event in page.items:
                if event.version == version and event.kind is GraphEventKind.PUBLISHED:
                    check_id = event.details.get("check_id")
                    if isinstance(check_id, str):
                        try:
                            run = await uow.graph_check_runs.get(CheckRunId(UUID(check_id)))
                        except ValueError:
                            return None
                        return run if run is not None and run.tenant_id == self._tenant_id else None
                    return None
            if page.next_cursor is None:
                return None
            after = page.next_cursor


def summarize_coverage(
    world: CoverageWorld, edges: Iterable[str], nodes: Iterable[str]
) -> CoverageSummary:
    all_edges, all_nodes = coverage_inventory(world.graph, subgraphs=world.subgraphs)
    seen_edges = all_edges.intersection(edges)
    seen_nodes = all_nodes.intersection(nodes)
    for edge in seen_edges:
        source, _, end = edge.partition("->")
        target, _, _ = end.partition(":")
        seen_nodes.update({source, target} & all_nodes)
    return CoverageSummary(
        len(seen_edges),
        len(all_edges),
        len(seen_nodes),
        len(all_nodes),
        tuple(sorted(all_edges - seen_edges)),
        tuple(sorted(all_nodes - seen_nodes)),
    )


def report_coverage(world: CoverageWorld, report: Mapping[str, JsonValue]) -> CoverageSummary:
    edges: set[str] = set()
    nodes: set[str] = set()
    scenarios = report.get("scenarios")
    if isinstance(scenarios, list):
        for scenario in scenarios:
            if not isinstance(scenario, dict):
                continue
            edges.update(_strings(scenario.get("edges_taken")))
            transcript = scenario.get("transcript")
            if isinstance(transcript, list):
                for line in transcript:
                    if isinstance(line, dict):
                        nodes.update(_strings(line.get("nodes")))
    return summarize_coverage(world, edges, nodes)


def _strings(values: JsonValue) -> Iterable[str]:
    return (value for value in values if isinstance(value, str)) if isinstance(values, list) else ()


def _report(run: CheckRun | None) -> Mapping[str, JsonValue]:
    return run.report if run is not None and run.report is not None else {}
