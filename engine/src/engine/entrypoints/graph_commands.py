"""`rengine graph …`: validate graph files; import, export, list, activate, take offline, retire
stored graphs.

`validate` reads files only (graph-format §10). The others work on the database, which is the
source of truth for graphs: `import` is the engineer path from files,
`export` writes a stored version back to files, and `list` / `activate` / `offline` /
`retire` are the CLI twins of the builder API. Thin: parse, call a use case, print.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from engine.application.builder.coverage import CoverageWorld, summarize_coverage
from engine.application.builder.exporting import ExportRefused, GraphExporter
from engine.application.builder.importing import (
    GraphImporter,
    ImportOutcome,
    ImportResult,
    ImportStatus,
    plan_import,
)
from engine.application.builder.lifecycle import GraphLifecycle, GraphSummary, Missing, Refused
from engine.domain.coverage import CoverageCriterion
from engine.graph.analysis.paths import (
    DEFAULT_MAX_PATHS,
    MAX_LOOP_UNROLL,
    MAX_PATHS,
    enumerate_paths,
    plan_paths,
)
from engine.graph.compiled import GraphRef
from engine.graph.compiler import CompileEnv, compile_graph
from engine.graph.linter.context import ValidationEnv
from engine.graph.loader import is_graph_dir, load_graph_dir, load_graph_file
from engine.graph.spec.graph import parse_graph_spec
from engine.graph.tools import TargetEnvironment
from engine.graph.validation import GraphReport, validate_path

EXTENSION_HELP = (
    "Extension hook 'module:function' that registers connector types, tools, and functions "
    "(repeatable)."
)
ACTOR_HELP = "Who is making the change (recorded in the audit trail)."
DEFAULT_ACTOR = "local"
USAGE_ERROR = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class GraphAdmin:
    """The stored-graph use cases on one database."""

    importer: GraphImporter
    exporter: GraphExporter
    lifecycle: GraphLifecycle


type GraphAdminFactory = Callable[[], AbstractAsyncContextManager[GraphAdmin]]


def create_graph_app(
    graph_env: Callable[[TargetEnvironment, Sequence[str]], ValidationEnv],
    admin: GraphAdminFactory | None = None,
    *,
    configured_target: Callable[[], TargetEnvironment] | None = None,
) -> typer.Typer:
    """`configured_target` is the target the engine processes load stored graphs with
    (`RE_TOOLS__TARGET`); `import` validates for it unless `--env` says otherwise."""
    app = typer.Typer(no_args_is_help=True)

    def run[T](action: Callable[[GraphAdmin], Awaitable[T]]) -> T:
        if admin is None:
            typer.echo("Stored graphs are not wired in this build.", err=True)
            raise typer.Exit(code=1)
        factory = admin

        async def go() -> T:
            async with factory() as services:
                return await action(services)

        return asyncio.run(go())

    def environment(env: TargetEnvironment, extension: list[str] | None) -> ValidationEnv:
        try:
            return graph_env(env, extension or [])
        except (ImportError, AttributeError, ValueError, TypeError) as error:
            typer.echo(f"cannot load extension hooks: {error}", err=True)
            raise typer.Exit(USAGE_ERROR) from error

    @app.command("paths")
    def paths(
        path: Path,
        criterion: CoverageCriterion = CoverageCriterion.EDGES,
        k: Annotated[int, typer.Option(min=0, max=MAX_LOOP_UNROLL)] = 1,
        max_paths: Annotated[int, typer.Option(min=1, max=MAX_PATHS)] = DEFAULT_MAX_PATHS,
    ) -> None:
        """List bounded paths in one graph file."""
        world = load_coverage_world(path, environment(TargetEnvironment.LOCAL, None))
        routes, truncated = plan_paths(
            world.graph, criterion, k=k, max_paths=max_paths, subgraphs=world.subgraphs
        )
        for route in routes:
            typer.echo(
                f"{route.id}: "
                + ("; ".join(s.edge.id for s in route.steps) or " → ".join(route.nodes))
            )
        if truncated:
            typer.echo(f"Path plan truncated at {max_paths} routes.", err=True)

    @app.command("coverage")
    def coverage(directory: Path) -> None:
        """Show the labelled edge and node coverage of the bounded path plan."""
        world = load_coverage_world(directory, environment(TargetEnvironment.LOCAL, None))
        plan = enumerate_paths(world.graph, subgraphs=world.subgraphs)
        summary = summarize_coverage(
            world, (s.edge.id for p in plan for s in p.steps), (n for p in plan for n in p.nodes)
        )
        typer.echo(f"Planned edges: {summary.covered_edges}/{summary.total_edges}")
        typer.echo(f"Planned nodes: {summary.covered_nodes}/{summary.total_nodes}")
        for edge in summary.uncovered_edges:
            typer.echo(f"  Uncovered: {edge}")

    @app.command("validate")
    def validate(
        directory: Annotated[
            Path, typer.Argument(help="A graph directory, or a directory of them.")
        ],
        env: Annotated[TargetEnvironment, typer.Option(help="Target environment (V014).")] = (
            TargetEnvironment.LOCAL
        ),
        extension: Annotated[
            list[str] | None, typer.Option("--extension", "-x", help=EXTENSION_HELP)
        ] = None,
    ) -> None:
        """Validate graph files; exit 1 if any graph has errors."""
        _require_dir(directory)
        reports = validate_path(directory, environment(env, extension))
        if not reports:
            typer.echo(f"{directory}: no graph.yaml or graph.json found", err=True)
            raise typer.Exit(USAGE_ERROR)
        for report in reports:
            typer.echo(_render(report))
        if any(not report.is_valid for report in reports):
            raise typer.Exit(1)

    @app.command("import")
    def import_graphs(
        directory: Annotated[
            Path, typer.Argument(help="A graph directory, or a directory of them.")
        ],
        activate: Annotated[
            bool, typer.Option(help="Activate root graphs that have no active version yet.")
        ] = False,
        actor: Annotated[str, typer.Option(help=ACTOR_HELP)] = DEFAULT_ACTOR,
        env: Annotated[
            TargetEnvironment | None,
            typer.Option(
                help="Target environment (V014); default: the configured RE_TOOLS__TARGET, "
                "the one engine processes load stored graphs with."
            ),
        ] = None,
        extension: Annotated[
            list[str] | None, typer.Option("--extension", "-x", help=EXTENSION_HELP)
        ] = None,
    ) -> None:
        """Validate graph files and store each new id@version as a published version.

        An id@version already stored with the same content is left alone; with different
        content it is refused (bump graph.version). Safe to run again. Exit 1 if any graph
        failed, or if --activate was refused for one (an intent another active graph
        serves)."""
        _require_dir(directory)
        target = env or (configured_target() if configured_target else TargetEnvironment.LOCAL)
        plan = plan_import(directory, environment(target, extension))
        if plan.is_empty:
            typer.echo(f"{directory}: no graph.yaml or graph.json found", err=True)
            raise typer.Exit(USAGE_ERROR)
        result = run(lambda s: s.importer.apply(plan, actor=actor, activate=activate))
        for outcome in result.outcomes:
            typer.echo(_import_line(outcome))
        typer.echo(_import_summary(result))
        if not result.ok:
            raise typer.Exit(1)

    @app.command("export")
    def export(
        ref: Annotated[str, typer.Argument(help="The stored version, id@version.")],
        directory: Annotated[Path, typer.Argument(help="Graph directory to write into.")],
        force: Annotated[bool, typer.Option(help="Overwrite existing files.")] = False,
    ) -> None:
        """Write a stored version as graph.yaml (+ tests.yaml when it has scenarios).

        YAML comments are not preserved: the database never stored them."""
        parsed = _ref(ref)
        exported = run(lambda s: s.exporter.export(parsed))
        if isinstance(exported, ExportRefused | Missing):
            typer.echo(exported.reason, err=True)
            raise typer.Exit(1)
        files = {"graph.yaml": exported.graph_yaml}
        if exported.tests_yaml is not None:
            files["tests.yaml"] = exported.tests_yaml
        existing = [name for name in files if (directory / name).exists()]
        if existing and not force:
            typer.echo(f"{directory}: {', '.join(existing)} exists; pass --force", err=True)
            raise typer.Exit(1)
        directory.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (directory / name).write_text(text, encoding="utf-8")
        typer.echo(f"{exported.ref} → {directory} ({', '.join(files)})")

    @app.command("list")
    def list_graphs() -> None:
        """Stored graphs: kind, active version, and every version with its status."""
        graphs = run(lambda s: s.lifecycle.list_graphs())
        if not graphs:
            typer.echo("No stored graphs. Seed them: rengine graph import graphs/ --activate")
            return
        typer.echo(f"{'GRAPH':<22} {'KIND':<9} {'ACTIVE':<7} VERSIONS")
        for graph in graphs:
            typer.echo(_list_line(graph))
        roots = sum(1 for g in graphs if g.active is not None)
        typer.echo(f"{len(graphs)} graphs, {roots} with an active version")

    @app.command("activate")
    def activate_version(
        ref: Annotated[str, typer.Argument(help="A published root graph version, id@version.")],
        actor: Annotated[str, typer.Option(help=ACTOR_HELP)] = DEFAULT_ACTOR,
    ) -> None:
        """Start new traversals of a root graph on this version (rollback = activate an
        earlier one). Running traversals keep their versions."""
        parsed = _ref(ref)
        result = run(lambda s: s.lifecycle.activate(parsed, actor=actor))
        if isinstance(result, Refused | Missing):
            typer.echo(f"refused: {result.reason}", err=True)
            raise typer.Exit(1)
        if not result.changed:
            typer.echo(f"{result.ref} is already active")
            return
        previous = f" (was version {result.previous})" if result.previous is not None else ""
        typer.echo(f"{result.ref} is now active{previous}")

    @app.command("offline")
    def take_offline(
        graph_id: Annotated[str, typer.Argument(help="A root graph id.")],
        actor: Annotated[str, typer.Option(help=ACTOR_HELP)] = DEFAULT_ACTOR,
    ) -> None:
        """Take a root graph offline: remove its active version, so routing stops
        offering its intents. Running traversals finish on their versions; `activate` brings
        it back."""
        result = run(lambda s: s.lifecycle.deactivate(graph_id, actor=actor))
        if isinstance(result, Refused | Missing):
            typer.echo(f"refused: {result.reason}", err=True)
            raise typer.Exit(1)
        if not result.changed:
            typer.echo(f"{graph_id} is already offline")
            return
        typer.echo(
            f"{graph_id} is offline (was version {result.previous}; "
            f"{result.open_traversals} open traversals finish on it)"
        )
        for note in result.notes:
            typer.echo(f"note: {note}")

    @app.command("retire")
    def retire_version(
        ref: Annotated[str, typer.Argument(help="A published version, id@version.")],
        actor: Annotated[str, typer.Option(help=ACTOR_HELP)] = DEFAULT_ACTOR,
    ) -> None:
        """Retire a version: it can never be active again; traversals pinned to it finish on
        it. The active version cannot be retired."""
        parsed = _ref(ref)
        result = run(lambda s: s.lifecycle.retire(parsed, actor=actor))
        if isinstance(result, Refused | Missing):
            typer.echo(f"refused: {result.reason}", err=True)
            raise typer.Exit(1)
        typer.echo(f"{result.ref} retired ({result.open_traversals} open traversals still pinned)")

    return app


def load_coverage_world(
    path: Path, env: ValidationEnv, *, graphs_dir: Path | None = None
) -> CoverageWorld:
    path = path.resolve()
    document = load_graph_dir(path) if path.is_dir() else load_graph_file(path)
    parsed = (
        parse_graph_spec(document.data, document.source)
        if not isinstance(document, list)
        else document
    )
    if isinstance(parsed, list):
        for diagnostic in parsed:
            typer.echo(diagnostic.message, err=True)
        raise typer.Exit(USAGE_ERROR)
    compile_env = CompileEnv(env.expressions, env.templates)
    graph = compile_graph(parsed, compile_env)
    directory = path if path.is_dir() else path.parent
    dependencies = {}
    for sibling in sorted((graphs_dir or directory.parent).resolve().iterdir()):
        if sibling == directory or not is_graph_dir(sibling):
            continue
        child = load_graph_dir(sibling)
        if isinstance(child, list):
            continue
        spec = parse_graph_spec(child.data, child.source)
        if not isinstance(spec, list):
            compiled = compile_graph(spec, compile_env)
            dependencies[compiled.ref] = compiled
    return CoverageWorld(graph, dependencies, compile_env.expressions)


def _require_dir(directory: Path) -> None:
    if not directory.exists():
        typer.echo(f"{directory}: no such directory", err=True)
        raise typer.Exit(USAGE_ERROR)


def _ref(text: str) -> GraphRef:
    parsed = GraphRef.parse(text)
    if parsed is None:
        typer.echo(f"{text!r} is not id@version (e.g. my_graph@1)", err=True)
        raise typer.Exit(USAGE_ERROR)
    return parsed


def _render(report: GraphReport) -> str:
    name = str(report.graph.ref) if report.graph else Path(report.location).parent.name
    errors = len(report.errors)
    warnings = len(report.diagnostics) - errors
    lines = [d.render() for d in report.diagnostics]
    status = "OK" if report.is_valid else "FAILED"
    lines.append(f"{name}: {status} ({errors} errors, {warnings} warnings) [{report.location}]")
    return "\n".join(lines)


def _import_line(outcome: ImportOutcome) -> str:
    name = outcome.ref or Path(outcome.location).parent.name
    line = f"{name}: {outcome.status.value}"
    if outcome.activated:
        line += " (activated)"
    if outcome.activation_refused:
        line += " (activation refused)"
    if outcome.detail:
        line += "\n  " + outcome.detail.replace("\n", "\n  ")
    return line


def _import_summary(result: ImportResult) -> str:
    failed = sum(1 for o in result.outcomes if o.is_failure)
    return (
        f"{len(result.outcomes)} graphs: {result.count(ImportStatus.IMPORTED)} imported, "
        f"{result.count(ImportStatus.UNCHANGED)} unchanged, {failed} failed; "
        f"{result.activated} activated"
    )


def _list_line(graph: GraphSummary) -> str:
    active = str(graph.active) if graph.active is not None else "-"
    versions = ", ".join(f"{v.version} {v.status.value}" for v in graph.versions)
    return f"{graph.graph_id:<22} {graph.kind.value:<9} {active:<7} {versions}"
