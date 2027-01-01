"""Generate and check routes from local graph files without writing builder drafts."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from engine.application.builder.catalog import describe_event_sources
from engine.application.builder.coverage import CoverageWorld, report_coverage
from engine.application.builder.findings import Finding, undrivable
from engine.application.builder.fixtures import Unsatisfiable, synthesize_fixture
from engine.application.builder.generation import (
    GenerationWorld,
    ScenarioSynthesizer,
    runnable_event_sources,
)
from engine.application.builder.ports import CheckCandidate, CheckReport, InlineFixture
from engine.bootstrap import (
    build_event_sources,
    build_graph_validation_env,
    configured_extension_hooks,
    graph_extensions,
    load_fixture_synthesizer,
)
from engine.domain.clock import SystemClock
from engine.domain.coverage import CoverageCriterion
from engine.domain.graph_record import GraphKindName
from engine.domain.values import JsonValue
from engine.entrypoints.graph_commands import load_coverage_world
from engine.graph.analysis.paths import DEFAULT_MAX_PATHS, enumerate_paths
from engine.runtime.graphs import spec_document
from simulator.check_world import check_row
from simulator.checker import SimulatorScenarioChecker
from simulator.harness import HarnessConfig
from simulator.harness.engine import harness_settings


def load_world(graph_dir: Path, *, graphs_dir: Path | None = None) -> CoverageWorld:
    settings = harness_settings(HarnessConfig(graph_under_test=graph_dir.resolve().name))
    env = build_graph_validation_env(extension_hooks=configured_extension_hooks(settings))
    return load_coverage_world(graph_dir, env, graphs_dir=graphs_dir)


async def local_check(
    world: CoverageWorld,
    scenarios: Sequence[JsonValue],
    *,
    follow_path: bool = False,
    fixtures: dict[str, InlineFixture] | None = None,
    config: HarnessConfig | None = None,
) -> CheckReport:
    graph = world.graph
    spec = graph.spec
    version = spec.graph.version
    now = SystemClock().now()
    rows = [
        check_row(dep.spec, kind=GraphKindName(dep.spec.graph.kind.value), now=now)
        for dep in world.subgraphs.values()
    ]
    config = config or HarnessConfig(graph_under_test=graph.id)
    checker = SimulatorScenarioChecker(models=harness_settings(config).models, config=config)
    return await checker.run(
        CheckCandidate(
            graph_id=graph.id,
            kind=GraphKindName(spec.graph.kind.value),
            base_version=version,
            install_version=version,
            spec=spec_document(spec),
            scenarios=tuple(scenarios),
            follow_path=follow_path,
            fixtures=fixtures or {},
        ),
        rows,
        active={row.graph_id: row.version for row in rows if row.kind is GraphKindName.ROOT},
    )


async def explore(
    graph_dir: Path,
    *,
    criterion: CoverageCriterion = CoverageCriterion.EDGES,
    k: int = 1,
    max_paths: int = DEFAULT_MAX_PATHS,
    fixture: str | None = None,
) -> CheckReport:
    world = load_world(graph_dir)
    settings = harness_settings(HarnessConfig(graph_under_test=world.graph.id))
    extensions = graph_extensions(configured_extension_hooks(settings))
    checker = SimulatorScenarioChecker(models=settings.models)
    generation = GenerationWorld(
        world,
        runnable_event_sources(
            describe_event_sources(build_event_sources(settings), extensions.types.definitions()),
            checker.supported_event_statuses(),
        ),
        fixture=fixture,
        status_controls=checker.status_controls(),
    )
    synthesizer = ScenarioSynthesizer()
    adapter = load_fixture_synthesizer(settings)
    scenarios: list[JsonValue] = []
    fixtures: dict[str, InlineFixture] = {}
    findings: list[Finding] = []
    for path in enumerate_paths(
        world.graph, criterion, k=k, max_paths=max_paths, subgraphs=world.subgraphs
    ):
        generated = synthesizer.from_path(path, generation)
        reason = generated.reason
        if reason is None and generated.needs_model:
            reason = "requires model input"
        scenario = dict(generated.scenario)
        if reason is None and generated.constraints and fixture is None:
            draft = synthesize_fixture(adapter, generated.constraints, None) if adapter else None
            if isinstance(draft, Unsatisfiable):
                reason = draft.reason
            elif draft is None:
                reason = "no fixture synthesizer"
            else:
                fixtures[path.id] = InlineFixture(base=draft.base, data=draft.data)
                scenario["fixture"] = {"ref": path.id}
        if reason is None:
            scenarios.append(scenario)
        else:
            findings.append(undrivable(path.id, scenario, reason))
    report = (
        await local_check(world, scenarios, follow_path=True, fixtures=fixtures)
        if scenarios
        else CheckReport.failure("none of the selected paths can be driven")
    )
    return replace(
        report,
        coverage=report_coverage(world, report.to_json()),
        findings=(*findings, *report.findings),
    )
