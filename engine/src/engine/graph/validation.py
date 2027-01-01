"""The validation pipeline: load → parse → compile → lint, for one graph or a directory.

`validate_path` takes a graph directory (its siblings are loaded to resolve subgraphs) or a
directory of graph directories (all are validated), and returns one report per graph.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from engine.graph import linter
from engine.graph.compiled import CompiledGraph
from engine.graph.compiler import CompileEnv, compile_graph
from engine.graph.diagnostics import Diagnostic, DiagnosticFactory, has_errors, sort_diagnostics
from engine.graph.linter.context import LintContext, ValidationEnv
from engine.graph.loader import LoadedDocument, is_graph_dir, load_graph_dir
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import STRUCTURE, GraphSpec, parse_graph_spec
from engine.graph.subgraphs import MappingSubgraphResolver, SubgraphResolver, SubgraphSummary


@dataclass(frozen=True, slots=True)
class GraphReport:
    """The outcome of validating one graph: the compiled graph (if it parsed) and findings."""

    location: str
    graph: CompiledGraph | None
    diagnostics: tuple[Diagnostic, ...] = field(default_factory=tuple)

    @property
    def is_valid(self) -> bool:
        return self.graph is not None and not has_errors(self.diagnostics)

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return tuple(d for d in self.diagnostics if d.is_error)


def validate_spec(
    spec: GraphSpec,
    env: ValidationEnv,
    *,
    subgraphs: SubgraphResolver | None = None,
    source: SourceMap | None = None,
) -> tuple[CompiledGraph, list[Diagnostic]]:
    """Compile and lint a parsed graph."""
    compiled = compile_graph(spec, CompileEnv(env.expressions, env.templates), source)
    context = LintContext(compiled, env, subgraphs or MappingSubgraphResolver())
    return compiled, sort_diagnostics(linter.run_rules(context))


def validate_document(
    data: Mapping[str, object],
    env: ValidationEnv,
    *,
    subgraphs: SubgraphResolver | None = None,
    source: SourceMap | None = None,
    location: str = "<graph>",
) -> GraphReport:
    """Validate graph data that is already loaded (e.g. built in memory by a test)."""
    source = source or SourceMap.empty(location)
    parsed = parse_graph_spec(data, source)
    if isinstance(parsed, list):
        return GraphReport(location, None, tuple(sort_diagnostics(parsed)))
    compiled, diagnostics = validate_spec(parsed, env, subgraphs=subgraphs, source=source)
    return GraphReport(location, compiled, tuple(diagnostics))


def validate_path(path: Path, env: ValidationEnv) -> list[GraphReport]:
    """Validate the graph in `path`, or every graph directory directly under `path`."""
    path = path.resolve()
    if is_graph_dir(path):
        siblings = _graph_dirs(path.parent)
        return validate_many(siblings, env, report_only=[path])
    return validate_many(_graph_dirs(path), env)


def validate_many(
    directories: Sequence[Path], env: ValidationEnv, *, report_only: Sequence[Path] | None = None
) -> list[GraphReport]:
    """Validate graph directories together, so subgraph references resolve across them."""
    loaded: dict[Path, LoadedDocument] = {}
    specs: dict[Path, GraphSpec] = {}
    early: dict[Path, list[Diagnostic]] = {}
    resolver = MappingSubgraphResolver()
    for directory in directories:
        document = load_graph_dir(directory)
        if isinstance(document, list):
            early[directory] = document
            continue
        loaded[directory] = document
        parsed = parse_graph_spec(document.data, document.source)
        if isinstance(parsed, list):
            early[directory] = parsed
            continue
        if resolver.summary(parsed.ref) is not None:
            early[directory] = [_duplicate(parsed.ref, document)]
            continue
        specs[directory] = parsed
        resolver.add(SubgraphSummary.of(parsed))
    wanted = [p.resolve() for p in report_only] if report_only is not None else None
    reports: list[GraphReport] = []
    for directory in directories:
        if wanted is not None and directory.resolve() not in wanted:
            continue
        location = str(loaded[directory].path) if directory in loaded else str(directory)
        if directory in early:
            reports.append(GraphReport(location, None, tuple(sort_diagnostics(early[directory]))))
            continue
        compiled, diagnostics = validate_spec(
            specs[directory], env, subgraphs=resolver, source=loaded[directory].source
        )
        reports.append(GraphReport(location, compiled, tuple(diagnostics)))
    return reports


def _graph_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return [root]
    return sorted(child for child in root.iterdir() if is_graph_dir(child))


def _duplicate(ref: str, document: LoadedDocument) -> Diagnostic:
    return DiagnosticFactory(document.source).at(
        STRUCTURE, ("graph", "id"), f"{ref} is defined by more than one graph directory"
    )
