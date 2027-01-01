"""`rengine sim run <graph dir>`: run a graph's `tests.yaml` against the in-process harness;
`rengine sim eval <file>`: orchestrator eval cases with the real model.

Published to the engine CLI through the `rengine.commands` entry point (the engine never
imports the simulator). Flow: `load_tests_file` → `run_suite(repeat=N)` →
`render_report` → exit code `SuiteResult.exit_code` (0 green, 1 failures, 2 usage/spec errors).
Real Gemini only: without `GOOGLE_API_KEY`, scenarios that reach a model fail,
and the model-use section says which ones those were.
"""

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from engine.bootstrap import migrate_database
from engine.domain.coverage import CoverageCriterion
from engine.domain.graph_check import CheckRunStatus
from engine.domain.values import JsonValue
from engine.entrypoints.cli import CommandGroup
from engine.graph.analysis.paths import DEFAULT_MAX_PATHS, MAX_LOOP_UNROLL, MAX_PATHS
from simulator.evals.command import EvalOptions, run_eval
from simulator.explore import explore as explore_graph
from simulator.explore import load_world, local_check
from simulator.harness import HarnessConfig, ModelUse, open_harness
from simulator.harness.database import NoDatabase, throwaway_postgres
from simulator.loader import LoadedSuite, find_tests_file, load_tests_file
from simulator.report import render_report
from simulator.results import ScenarioRun
from simulator.suite import UnknownScenarios, run_suite

USAGE_ERROR = 2


def create_sim_group() -> CommandGroup:
    """Entry point `rengine.commands:sim`."""
    return CommandGroup(name="sim", help="Run graph scenarios (tests.yaml).", app=create_sim_app())


def create_sim_app() -> typer.Typer:
    app = typer.Typer(no_args_is_help=True)

    @app.callback()
    def sim() -> None:
        """Run graph scenarios (tests.yaml) against the in-process harness."""

    @app.command("run")
    def run(
        graph_dir: Annotated[Path, typer.Argument(help="Graph directory holding tests.yaml.")],
        scenario: Annotated[
            list[str] | None, typer.Option("--scenario", "-s", help="Run only this id.")
        ] = None,
        repeat: Annotated[
            int | None, typer.Option(min=1, help="Runs per scenario (overrides `repeat`).")
        ] = None,
        graphs: Annotated[
            Path | None, typer.Option(help="Graphs to load (default: GRAPH_DIR's parent).")
        ] = None,
        database_url: Annotated[
            str | None,
            typer.Option(
                help="Throwaway Postgres to use (wiped per scenario); default: a testcontainer."
            ),
        ] = None,
        memory: Annotated[
            bool, typer.Option(help="Use in-memory repositories instead of Postgres.")
        ] = False,
    ) -> None:
        """Run the scenarios of GRAPH_DIR/tests.yaml and print the report."""
        loaded = _load(graph_dir)
        config = HarnessConfig(
            graphs_dir=(graphs or graph_dir.resolve().parent),
            graph_under_test=graph_dir.resolve().name,
        )
        code = _run(loaded, config, tuple(scenario or ()), repeat, database_url, memory=memory)
        raise typer.Exit(code)

    @app.command("explore")
    def explore(
        graph_dir: Path,
        criterion: CoverageCriterion = CoverageCriterion.EDGES,
        k: Annotated[int, typer.Option(min=0, max=MAX_LOOP_UNROLL)] = 1,
        max_paths: Annotated[int, typer.Option(min=1, max=MAX_PATHS)] = DEFAULT_MAX_PATHS,
        fixture: Annotated[str | None, typer.Option(help="Use this packaged fixture.")] = None,
    ) -> None:
        """Generate and run routes in isolated local check worlds."""
        report = asyncio.run(
            explore_graph(
                graph_dir,
                criterion=criterion,
                k=k,
                max_paths=max_paths,
                fixture=fixture,
            )
        )
        for scenario in report.scenarios:
            typer.echo(f"{scenario.scenario_id}: {scenario.status.value}")
        if report.coverage is not None:
            coverage = report.coverage
            typer.echo(
                f"Coverage: {coverage.covered_edges}/{coverage.total_edges} edges, "
                f"{coverage.covered_nodes}/{coverage.total_nodes} nodes"
            )
        for finding in report.findings:
            typer.echo(f"{finding.kind}: {finding.path_id} ({finding.node}): {finding.message}")
        if report.error:
            typer.echo(report.error, err=True)
        raise typer.Exit(0 if report.status is CheckRunStatus.PASSED else 1)

    @app.command("eval")
    def evaluate(
        suite: Annotated[Path, typer.Argument(help="The eval file (*.evals.yaml).")],
        model: Annotated[
            str | None,
            typer.Option(help="Model id for the orchestrator tier (default: the configured one)."),
        ] = None,
        repeat: Annotated[
            int | None, typer.Option(min=1, help="Runs per case (default: each case's, 3).")
        ] = None,
        case: Annotated[list[str] | None, typer.Option("--case", help="Only this case.")] = None,
        family: Annotated[
            list[str] | None, typer.Option("--family", help="Only this family.")
        ] = None,
        tag: Annotated[list[str] | None, typer.Option("--tag", help="Only cases with it.")] = None,
        parallel: Annotated[
            int,
            typer.Option(
                "--parallel",
                "--concurrency",
                min=1,
                help="Conversations at once, each in its own world (1: one after another).",
            ),
        ] = 1,
        no_model: Annotated[
            bool,
            typer.Option(
                "--no-model",
                help="Empty readings instead of the model; checks after typed messages SKIPPED.",
            ),
        ] = False,
        baseline: Annotated[
            Path | None, typer.Option(help="Baseline file (default: beside the suite).")
        ] = None,
        write_baseline: Annotated[
            bool, typer.Option(help="Write this run as the baseline (no comparison).")
        ] = False,
        margin: Annotated[
            float, typer.Option(min=0.0, max=1.0, help="Allowed fall of a family score.")
        ] = 0.10,
        markdown: Annotated[Path | None, typer.Option(help="Save the report here.")] = None,
        json_out: Annotated[
            Path | None, typer.Option("--json", help="Save per-case results as JSON here.")
        ] = None,
        runs_json: Annotated[
            Path | None,
            typer.Option(
                "--runs-json", help="Save every run's messages, readings and plans as JSON here."
            ),
        ] = None,
    ) -> None:
        """Run orchestrator eval cases with the real model; not part of make check."""
        options = EvalOptions(
            suite=suite,
            model=model,
            repeat=repeat,
            cases=tuple(case or ()),
            families=tuple(family or ()),
            tags=tuple(tag or ()),
            concurrency=parallel,
            model_on=not no_model,
            baseline=baseline,
            write_baseline=write_baseline,
            margin=margin,
            markdown=markdown,
            json_out=json_out,
            runs_json_out=runs_json,
        )
        raise typer.Exit(asyncio.run(run_eval(options, typer.echo)))

    return app


def _load(graph_dir: Path) -> LoadedSuite:
    path = find_tests_file(graph_dir)
    if path is None:
        typer.echo(f"{graph_dir}: no tests.yaml", err=True)
        raise typer.Exit(USAGE_ERROR)
    loaded = load_tests_file(path)
    if isinstance(loaded, list):
        for error in loaded:
            typer.echo(error.render(), err=True)
        raise typer.Exit(USAGE_ERROR)
    return loaded


def _run(
    loaded: LoadedSuite,
    config: HarnessConfig,
    scenario_ids: tuple[str, ...],
    repeat: int | None,
    database_url: str | None,
    *,
    memory: bool,
) -> int:
    if memory:
        return asyncio.run(_suite(loaded, config, scenario_ids, repeat))
    if database_url is not None:
        return asyncio.run(_suite(loaded, config.on(database_url), scenario_ids, repeat))
    try:
        with throwaway_postgres() as url:
            return asyncio.run(_suite(loaded, config.on(url), scenario_ids, repeat))
    except NoDatabase as error:
        typer.echo(f"{error} (or pass --memory)", err=True)
        return USAGE_ERROR


async def _suite(
    loaded: LoadedSuite, config: HarnessConfig, scenario_ids: tuple[str, ...], repeat: int | None
) -> int:
    if any(scenario.input is not None for scenario in loaded.suite.scenarios):
        return await _standalone_suite(loaded, config, scenario_ids, repeat)
    async with open_harness(config) as harness:
        if not harness.model_configured:
            typer.echo("GOOGLE_API_KEY is not set: scenarios that reach a model will fail.")

        def progress(run: ScenarioRun) -> None:
            typer.echo(f"  {run.scenario_id} run {run.attempt}: {run.status.value}")

        result = await run_suite(
            loaded,
            driver=harness.driver,
            probe=harness.probe,
            repeat=repeat,
            scenario_ids=scenario_ids,
            on_run=progress,
        )
        if isinstance(result, UnknownScenarios):
            typer.echo(result.reason, err=True)
            return USAGE_ERROR
        typer.echo(render_report(result))
        typer.echo(render_model_use(harness.model_use))
        return result.exit_code


async def _standalone_suite(
    loaded: LoadedSuite, config: HarnessConfig, scenario_ids: tuple[str, ...], repeat: int | None
) -> int:
    wanted = set(scenario_ids)
    known = {scenario.id for scenario in loaded.suite.scenarios}
    if unknown := wanted - known:
        typer.echo(f"unknown scenarios: {', '.join(sorted(unknown))}", err=True)
        return USAGE_ERROR
    if config.database_url is not None:
        await asyncio.to_thread(migrate_database, config.database_url)
    world = load_world(loaded.path.parent, graphs_dir=config.graphs_dir)
    result = 0
    model_use: dict[str, ModelUse] = {}
    for scenario in loaded.suite.scenarios:
        if wanted and scenario.id not in wanted:
            continue
        document: dict[str, JsonValue] = scenario.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=True,
        )
        for attempt in range(1, (repeat or scenario.repeat) + 1):
            report = await local_check(world, [document], config=config)
            typer.echo(f"  {scenario.id} run {attempt}: {report.status.value}")
            if report.status is not CheckRunStatus.PASSED:
                result = 1
            if report.error:
                typer.echo(report.error, err=True)
            for entry in report.scenarios:
                use = model_use.setdefault(entry.scenario_id, ModelUse())
                use.calls += entry.model_calls
                use.blocked = use.blocked or entry.model_blocked
                for failure in entry.failures:
                    typer.echo(f"    {failure}", err=True)
    typer.echo(render_model_use(model_use))
    return result


def render_model_use(uses: dict[str, ModelUse]) -> str:
    """Which scenarios reached a model (and so need `GOOGLE_API_KEY`)."""
    needing = {sid: use for sid, use in uses.items() if use.needs_model}
    lines = ["model use:"]
    if not needing:
        lines.append("  no scenario reached a model (all turns bound in Layer 1)")
    for scenario_id, use in needing.items():
        blocked = " — blocked: GOOGLE_API_KEY not set" if use.blocked else ""
        lines.append(f"  {scenario_id}: {use.calls} model call(s){blocked}")
    return "\n".join(lines)
