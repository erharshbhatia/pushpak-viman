"""The simulator's `ScenarioChecker`: a draft's scenarios against an isolated world.

Loaded by the engine from `RE_BUILDER__SCENARIO_CHECKER=simulator.checker:create` (the
engine never imports the simulator). Each check builds a fresh world per scenario exactly as
`rengine sim run --memory` does: memory repositories (never the live database), the in-process
the tenant's mock, one frozen clock, real Gemini (without `GOOGLE_API_KEY` a scenario that
needs a model ends ERROR with that message, and so does the check).

The world holds the published `dependencies` as stored rows, the active pointers given, and
the candidate installed as `candidate.install_version`:
- a root candidate runs as the version publishing would give it, and is the active version
  of its graph id;
- a subgraph candidate is a **stand-in**: it replaces the stored `id@base_version`, so the
  stored callers that pin that version run the candidate, and scenarios exercise it through
  them (a subgraph has no traversal of its own; `assert.outcome` reads the root). A new
  subgraph runs as its next version, which no stored caller pins.

A subgraph scenario with `input:` is **standalone** (`check_world.py`): its world's
only active root is the generated harness root, which starts the candidate with those inputs
when the scenario begins and ends with the candidate's outcome. That is how a new subgraph,
which no caller pins yet, passes a check. Through-a-caller and standalone scenarios can share
one suite; the report keeps the suite's order.

Every scenario runs once. The report maps the simulator's results to the
engine's `CheckReport`.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from functools import partial

from engine.application.builder.activation import declared_intents
from engine.application.builder.diagnosis import graph_node_names
from engine.application.builder.generation import StatusControl
from engine.application.builder.ports import (
    CheckCandidate,
    CheckReport,
    ScenarioReport,
    ScenarioStatus,
    TranscriptEntry,
)
from engine.domain.clock import Clock, SystemClock
from engine.domain.graph_record import GraphKindName, PublishedGraph
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.settings import ModelSettings, Settings
from simulator.check_world import (
    HARNESS_START,
    ROOT_INPUT,
    SUBGRAPH_START_INPUTS,
    check_row,
    error_report,
    harness_row,
    standalone_groups,
)
from simulator.diagnostics import scenario_diagnosis
from simulator.harness.config import HarnessConfig
from simulator.harness.driver import NO_MODEL_KEY, HarnessDriver
from simulator.harness.engine import (
    EngineWorldFactory,
    StoredGraphs,
    harness_settings,
)
from simulator.harness.models import ModelUse
from simulator.harness.probe import HarnessProbe
from simulator.loader import SpecError, parse_scenarios
from simulator.plain import plain_failure
from simulator.provider import TenantProvider, configured_provider
from simulator.results import ScenarioRun
from simulator.runner import ScenarioRunner
from simulator.spec import Scenario, TestSuite

SCENARIOS_FILE = "<draft scenarios>"
SCENARIO_CODE = "SCENARIO"


def create(settings: Settings) -> "SimulatorScenarioChecker":
    """The `RE_BUILDER__SCENARIO_CHECKER` factory: the engine passes its settings, whose
    model settings (the key and the tiers) the check worlds use."""
    return SimulatorScenarioChecker(models=settings.models)


class SimulatorScenarioChecker:
    def supported_event_statuses(self) -> Mapping[str, Sequence[str]]:
        return self._provider.event_statuses

    def status_controls(self) -> tuple[StatusControl, ...]:
        return self._provider.status_controls()

    def __init__(
        self,
        *,
        models: ModelSettings,
        clock: Clock | None = None,
        config: HarnessConfig | None = None,
    ) -> None:
        self._models = models
        self._clock = clock or SystemClock()
        """Measures durations only; every world runs on its own frozen clock."""
        self._config = config
        self._provider: TenantProvider = (
            config.provider if config is not None else configured_provider()
        )

    def validate(self, scenarios: Sequence[JsonValue]) -> list[Diagnostic]:
        parsed = parse_scenarios(scenarios, file=SCENARIOS_FILE)
        if isinstance(parsed, TestSuite):
            return []
        return [_diagnostic(error) for error in parsed]

    async def run(
        self,
        candidate: CheckCandidate,
        dependencies: Sequence[PublishedGraph],
        *,
        active: Mapping[str, int],
    ) -> CheckReport:
        started = self._clock.now()
        installed = f"{candidate.graph_id}@{candidate.install_version}"
        try:
            report = await self._run(candidate, dependencies, active, installed, started)
        except Exception as error:  # reporting boundary: a broken world is an ERROR report
            report = CheckReport.failure(
                f"the check world failed: {type(error).__name__}: {error}", installed_as=installed
            )
        return report

    async def _run(
        self,
        candidate: CheckCandidate,
        dependencies: Sequence[PublishedGraph],
        active: Mapping[str, int],
        installed: str,
        started: datetime,
    ) -> CheckReport:
        suite = parse_scenarios(candidate.scenarios, file=SCENARIOS_FILE)
        if not isinstance(suite, TestSuite):
            problems = "; ".join(f"{e.yaml_path}: {e.message}" for e in suite)
            return CheckReport.failure(f"the scenarios are invalid: {problems}")
        row = candidate_row(candidate, now=started)
        if isinstance(row, str):
            return CheckReport.failure(row, installed_as=installed)
        rows = tuple(
            dep
            for dep in dependencies
            if (dep.graph_id, dep.version) != (row.graph_id, row.version)
        )
        notes: list[str] = []
        reports: dict[str, ScenarioReport] = {}
        through = [s for s in suite.scenarios if s.input is None]
        if candidate.kind is not GraphKindName.ROOT:
            refused = [s for s in through if s.start_inputs is not None]
            reports.update({s.id: error_report(s, SUBGRAPH_START_INPUTS) for s in refused})
            through = [s for s in through if s.start_inputs is None]
        if through:
            ran = await self._through_callers(candidate, (*rows, row), active, through, notes)
            if isinstance(ran, str):
                return CheckReport.failure(ran, installed_as=installed)
            reports.update({report.scenario_id: report for report in ran})
        reports.update(
            await self._standalone(candidate, rows, row, suite.scenarios, notes, now=started)
        )
        if self._models.google_api_key is None:
            notes.append("GOOGLE_API_KEY is not set")
        report = CheckReport.of(
            [reports[scenario.id] for scenario in suite.scenarios],
            installed_as=installed,
            duration_s=(self._clock.now() - started).total_seconds(),
            notes=list(dict.fromkeys(notes)),
        )
        return replace(
            report, findings=tuple(f for entry in reports.values() for f in entry.findings)
        )

    async def _through_callers(
        self,
        candidate: CheckCandidate,
        rows: tuple[PublishedGraph, ...],
        active: Mapping[str, int],
        scenarios: Sequence[Scenario],
        notes: list[str],
    ) -> list[ScenarioReport] | str:
        """Scenarios without `input:`: the live roots (and a root candidate) route the
        customer; a subgraph candidate runs under the stored callers that pin it. A world
        with a graph that does not compile is no verdict (the reason)."""
        world_active = dict(active)
        if candidate.kind is GraphKindName.ROOT:
            world_active[candidate.graph_id] = candidate.install_version
        factory = self._factory(candidate, rows, world_active, graph_under_test=candidate.graph_id)
        loaded = await factory.preload()
        if loaded.broken:
            return (
                f"{', '.join(loaded.broken)} did not compile in the check world: the candidate "
                "must validate, and a subgraph stand-in must keep the interface its callers use"
            )
        notes.extend(_drift_notes(loaded.lint_drift))
        return await self._scenarios(factory, candidate, scenarios)

    async def _standalone(
        self,
        candidate: CheckCandidate,
        rows: tuple[PublishedGraph, ...],
        row: PublishedGraph,
        scenarios: Sequence[Scenario],
        notes: list[str],
        *,
        now: datetime,
    ) -> dict[str, ScenarioReport]:
        """Scenarios with `input:`: each group of equal inputs runs in a world
        whose only active root is the harness root calling the candidate."""
        groups = standalone_groups(scenarios)
        if not groups:
            return {}
        members = [scenario for group in groups for scenario in group.scenarios]
        spec = parse_graph_spec(row.spec, SourceMap.empty(SCENARIOS_FILE))
        if candidate.kind is GraphKindName.ROOT or isinstance(spec, list):
            reason = ROOT_INPUT if candidate.kind is GraphKindName.ROOT else "does not parse"
            return {s.id: error_report(s, reason) for s in members}
        installed = GraphRef(row.graph_id, row.version)
        reports: dict[str, ScenarioReport] = {}
        for group in groups:
            harness = harness_row(spec, installed, group.inputs, now=now)
            if isinstance(harness, str):
                reports.update({s.id: error_report(s, harness) for s in group.scenarios})
                continue
            factory = self._factory(
                candidate,
                (*rows, row, harness),
                {harness.graph_id: harness.version},
                graph_under_test=harness.graph_id,
            )
            loaded = await factory.preload()
            needed = {str(installed), f"{harness.graph_id}@{harness.version}"}
            unloaded = sorted(needed & {*loaded.broken, *loaded.missing_subgraph})
            if unloaded:
                reason = (
                    f"{', '.join(unloaded)} did not load in the standalone check world (it "
                    "does not compile, or a subgraph it calls is missing)"
                )
                reports.update({s.id: error_report(s, reason) for s in group.scenarios})
                continue
            notes.extend(_drift_notes(r for r in loaded.lint_drift if r in needed))
            ran = await self._scenarios(
                factory,
                candidate,
                group.scenarios,
                start_button=HARNESS_START,
            )
            reports.update({report.scenario_id: report for report in ran})
        return reports

    def _factory(
        self,
        candidate: CheckCandidate,
        rows: tuple[PublishedGraph, ...],
        active: Mapping[str, int],
        *,
        graph_under_test: str,
    ) -> EngineWorldFactory:
        config = (
            replace(self._config, graph_under_test=graph_under_test)
            if self._config is not None
            else HarnessConfig(graph_under_test=graph_under_test, provider=self._provider)
        )
        settings = harness_settings(config).model_copy(update={"models": self._models})
        if candidate.kind is GraphKindName.ROOT:
            # As `sim run` and the workflow guard do: a replaced special graph is not in the world.
            gone = {
                ref.id
                for ref in replaced_special(
                    settings, rows, candidate.graph_id, candidate.install_version
                ).values()
            }
            rows = tuple(row for row in rows if row.graph_id not in gone)
            active = {key: value for key, value in active.items() if key not in gone}
        return EngineWorldFactory(
            config,
            graphs=StoredGraphs(rows, active),
            settings=pin_candidate(settings, candidate),
            configure_logs=False,
        )

    async def _scenarios(
        self,
        factory: EngineWorldFactory,
        candidate: CheckCandidate,
        scenarios: Sequence[Scenario],
        *,
        start_button: str | None = None,
    ) -> list[ScenarioReport]:
        driver = HarnessDriver(factory, start_button=start_button, fixtures=candidate.fixtures)
        probe = HarnessProbe(
            lambda: driver.world,
            coverage_graph=GraphRef(candidate.graph_id, candidate.install_version),
            include_welcome=candidate.kind is not GraphKindName.SUBGRAPH,
        )
        runner = ScenarioRunner(driver=driver, probe=probe)
        graph = factory.graphs.get(GraphRef(candidate.graph_id, candidate.install_version))
        names = graph_node_names(graph, factory.graphs.get) if graph is not None else {}
        if candidate.kind is GraphKindName.SUBGRAPH:
            names |= {f"{candidate.graph_id}/{node}": label for node, label in names.items()}
        reports: list[ScenarioReport] = []
        try:
            for scenario in scenarios:
                began = self._clock.now()
                run = await runner.run(
                    scenario,
                    observe_route=partial(probe.route_observation, names=names),
                    follow_path=candidate.follow_path,
                    explain_route=partial(
                        probe.explain_divergence, graphs=factory.graphs, names=names
                    ),
                )
                use = factory.model_use.get(scenario.id, ModelUse())
                elapsed = (self._clock.now() - began).total_seconds()
                reports.append(
                    scenario_report(
                        scenario,
                        run,
                        use,
                        duration_s=elapsed,
                        names=names,
                        fixture_label=driver.fixture_label,
                    )
                )
        finally:
            await driver.end_scenario()
        return reports


def pin_candidate(settings: Settings, candidate: CheckCandidate) -> Settings:
    """A root candidate that the conversation layer starts by a pinned ref (the emergency or
    handoff graph, `ConversationSettings`) is pinned at its installed version, so those
    scenarios run the candidate and not the stored version."""
    if candidate.kind is not GraphKindName.ROOT:
        return settings
    return pin_installed(settings, candidate.graph_id, candidate.install_version)


def pin_installed(settings: Settings, graph_id: str, version: int) -> Settings:
    """`settings` with the emergency or handoff ref moved to `graph_id@version` when it names
    that graph id (a check or preview world running another version of it); unchanged
    otherwise."""
    installed = f"{graph_id}@{version}"
    conversation = settings.conversation
    updates = {
        name: installed
        for name in ("emergency_graph", "handoff_graph")
        if str(getattr(conversation, name)).partition("@")[0] == graph_id
    }
    if not updates:
        return settings
    return settings.model_copy(update={"conversation": conversation.model_copy(update=updates)})


def replaced_special(
    settings: Settings, rows: Iterable[PublishedGraph], graph_id: str, version: int
) -> dict[str, GraphRef]:
    """The pinned special graphs that `graph_id@version` replaces under another id (it serves
    one of their intents), by setting name."""
    stored = {(row.graph_id, row.version): row for row in rows}
    installed = stored.get((graph_id, version))
    if installed is None:
        return {}
    intents = set(declared_intents(installed.spec))
    replaced: dict[str, GraphRef] = {}
    for name in ("emergency_graph", "handoff_graph"):
        ref = GraphRef.parse(str(getattr(settings.conversation, name)))
        if ref is None or ref.id == graph_id:
            continue
        pinned = stored.get((ref.id, ref.version))
        if pinned is not None and intents & set(declared_intents(pinned.spec)):
            replaced[name] = ref
    return replaced


def take_over_special(
    settings: Settings,
    rows: Iterable[PublishedGraph],
    active: Mapping[str, int],
    graph_id: str,
    version: int,
) -> tuple[Settings, Mapping[str, int]]:
    """For a test chat, where a real model reads a hazard: a replacement is pinned in place of
    the special graph it replaces, as at go-live, and the old one is not active."""
    replaced = replaced_special(settings, rows, graph_id, version)
    if not replaced:
        return settings, active
    conversation = settings.conversation.model_copy(
        update=dict.fromkeys(replaced, f"{graph_id}@{version}")
    )
    gone = {ref.id for ref in replaced.values()}
    return (
        settings.model_copy(update={"conversation": conversation}),
        {key: value for key, value in active.items() if key not in gone},
    )


def candidate_row(candidate: CheckCandidate, *, now: datetime) -> PublishedGraph | str:
    """The candidate as a published row of its check world (`graph.version` set to
    `install_version`), or why it cannot be one."""
    header = candidate.spec.get("graph")
    if not isinstance(header, dict):
        return "the candidate has no `graph` header"
    document: dict[str, JsonValue] = {
        **candidate.spec,
        "graph": {**header, "version": candidate.install_version},
    }
    parsed = parse_graph_spec(document, SourceMap.empty(SCENARIOS_FILE))
    if isinstance(parsed, list):
        return f"the candidate does not parse: {parsed[0].yaml_path}: {parsed[0].message}"
    mismatch = _identity_mismatch(candidate, parsed)
    if mismatch is not None:
        return mismatch
    return check_row(parsed, kind=candidate.kind, now=now, scenarios=candidate.scenarios)


def _drift_notes(refs: Iterable[str]) -> list[str]:
    return [
        f"{ref} fails validation in the check world (loaded anyway, as a stored version "
        "is); validate the draft and its callers"
        for ref in refs
    ]


def _identity_mismatch(candidate: CheckCandidate, spec: GraphSpec) -> str | None:
    if spec.graph.id != candidate.graph_id:
        return f"the candidate's graph.id is {spec.graph.id!r}, not {candidate.graph_id!r}"
    if spec.graph.kind.value != candidate.kind.value:
        return (
            f"the candidate's graph.kind is {spec.graph.kind.value}, the draft's {candidate.kind}"
        )
    return None


def scenario_report(
    scenario: Scenario,
    run: ScenarioRun,
    use: ModelUse,
    *,
    duration_s: float,
    names: Mapping[str, str] | None = None,
    fixture_label: str | None = None,
) -> ScenarioReport:
    failures = tuple(
        (f"script[{f.entry_index}]: " if f.entry_index is not None else "") + f.message
        for f in run.failures
    )
    status = ScenarioStatus(run.status.value)
    if use.blocked:
        # A model was needed and there is no key: no verdict on the candidate.
        status = ScenarioStatus.ERROR
        if NO_MODEL_KEY not in " ".join(failures):
            failures = (*failures, NO_MODEL_KEY)
    first = run.failures[0] if run.failures else None
    failure = plain_failure(first) if first is not None else None
    if use.blocked and failure is None:
        failure = NO_MODEL_KEY
    return ScenarioReport(
        scenario_id=scenario.id,
        title=scenario.title,
        status=status,
        failures=failures,
        model_calls=use.calls,
        model_blocked=use.blocked,
        duration_s=duration_s,
        edges_taken=run.edges_taken,
        findings=run.findings,
        transcript=tuple(
            TranscriptEntry(
                kind=line.kind.value,
                text=line.text,
                entry=line.entry_index,
                nodes=line.nodes,
                edges=line.edges,
            )
            for line in run.transcript.lines
        ),
        failure=failure,
        failure_entry=first.entry_index if first is not None else None,
        failure_node=first.node if first is not None else None,
        diagnosis=scenario_diagnosis(
            scenario,
            run,
            status=status,
            model_blocked=use.blocked,
            names=names,
            fixture_label=fixture_label,
        ),
    )


def _diagnostic(error: SpecError) -> Diagnostic:
    return Diagnostic(
        code=SCENARIO_CODE,
        severity=Severity.ERROR,
        message=error.message,
        yaml_path=error.yaml_path,
        file=None,
    )
