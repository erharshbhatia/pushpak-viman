"""GraphSpec → CompiledGraph: compile every expression, check every template, normalize edges.

The compiler is tolerant: an expression or template that fails becomes a `CompileIssue`
(reported by V005 / V011) and the rest of the graph still compiles, so one run of the
validator reports everything at once.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from engine.expr.port import ROOT_NAMES, CompiledExpr, ExprError, ExpressionEngine, ExprScope
from engine.graph.compiled import (
    CompiledEdge,
    CompiledGraph,
    CompiledNode,
    CompiledPolicy,
    CompiledResponse,
    CompiledRule,
    CompiledSite,
    CompileIssue,
    EdgeBranch,
    GraphRef,
    site_key,
)
from engine.graph.positions import SourceMap, YamlPath
from engine.graph.spec.common import CelSource
from engine.graph.spec.graph import GraphSpec
from engine.graph.spec.manifest import GraphKind
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.policies import PolicySpec
from engine.graph.spec.responses import ResponseSpec
from engine.graph.templates import TemplateAnalysis, TemplateError, TemplateSyntax
from engine.graph.types import LOCAL, FieldDef, TypeDef, TypeParseError, parse_type

EXPRESSIONS = "V005"
RESPONSES = "V011"


@dataclass(frozen=True, slots=True)
class CompileEnv:
    expressions: ExpressionEngine
    templates: TemplateSyntax


def graph_scope(spec: GraphSpec) -> ExprScope:
    """Root names an expression in this graph may read (`input` only in subgraphs)."""
    names = ROOT_NAMES if spec.graph.kind is GraphKind.SUBGRAPH else ROOT_NAMES - {"input"}
    return ExprScope(names)


def compile_graph(
    spec: GraphSpec, env: CompileEnv, source: SourceMap | None = None
) -> CompiledGraph:
    compiler = _Compiler(env, graph_scope(spec))
    nodes = {node_id: compiler.node(node_id, node) for node_id, node in spec.nodes.items()}
    policies = {pid: compiler.policy(pid, policy) for pid, policy in spec.policies.items()}
    responses = {rid: compiler.response(rid, resp) for rid, resp in spec.responses.items()}
    local_types = compiler.local_types(spec)
    return CompiledGraph(
        ref=GraphRef(spec.graph.id, spec.graph.version),
        spec=spec,
        nodes=nodes,
        policies=policies,
        responses=responses,
        local_types=local_types,
        source=source or SourceMap.empty(),
        issues=tuple(compiler.issues),
    )


class _Compiler:
    def __init__(self, env: CompileEnv, scope: ExprScope) -> None:
        self._env = env
        self._scope = scope
        self.issues: list[CompileIssue] = []

    def expression(
        self, source: CelSource, path: YamlPath, locals_: frozenset[str] = frozenset()
    ) -> CompiledExpr | None:
        compiled = self._env.expressions.compile(source, self._scope.with_locals(*locals_))
        if isinstance(compiled, ExprError):
            message = f"expression {source!r}: {compiled.message}"
            if compiled.column and "column" not in compiled.message:
                message += f" (column {compiled.column})"
            self.issues.append(CompileIssue(EXPRESSIONS, path, message))
            return None
        return compiled

    def node(self, node_id: str, spec: NodeSpecBase) -> CompiledNode:
        base: YamlPath = ("nodes", node_id)
        sites: list[CompiledSite] = []
        exprs: dict[str, CompiledExpr] = {}
        for site in spec.expression_sites():
            compiled = self.expression(site.source, (*base, *site.path), site.locals)
            sites.append(CompiledSite(site, compiled))
            if compiled is not None:
                exprs[site_key(site.path)] = compiled
        edges: dict[str, CompiledEdge] = {}
        for label, edge in spec.edges.items():
            if isinstance(edge, str):
                edges[label] = CompiledEdge(label, (EdgeBranch(None, edge),))
                continue
            branches = tuple(
                EdgeBranch(exprs.get(site_key(("edges", label, i, "when"))), target.to)
                for i, target in enumerate(edge)
            )
            edges[label] = CompiledEdge(label, branches)
        return CompiledNode(node_id, spec, edges, exprs, tuple(sites))

    def policy(self, policy_id: str, spec: PolicySpec) -> CompiledPolicy:
        base: YamlPath = ("policies", policy_id)
        rules = []
        for index, rule in enumerate(spec.rules):
            when = self.expression(rule.when, (*base, "rules", index, "when"))
            then = self._mapping(rule.then, (*base, "rules", index, "then"))
            rules.append(CompiledRule(rule.id, when, then))
        on_unknown = (
            self._mapping(spec.on_unknown, (*base, "on_unknown")) if spec.on_unknown else None
        )
        return CompiledPolicy(policy_id, spec, tuple(rules), on_unknown)

    def _mapping(self, values: Mapping[str, CelSource], base: YamlPath) -> dict[str, CompiledExpr]:
        compiled: dict[str, CompiledExpr] = {}
        for key, source in values.items():
            expr = self.expression(source, (*base, key))
            if expr is not None:
                compiled[key] = expr
        return compiled

    def response(self, response_id: str, spec: ResponseSpec) -> CompiledResponse:
        analyses: dict[tuple[str, str, str], TemplateAnalysis] = {}
        for key, text in spec.templates():
            result = self._env.templates.analyze(text)
            if isinstance(result, TemplateError):
                where = f" (template line {result.line})" if result.line else ""
                path = ("responses", response_id, *key)
                self.issues.append(CompileIssue(RESPONSES, path, f"{result.message}{where}"))
            else:
                analyses[key] = result
        attachments = (
            self.expression(spec.attachments, ("responses", response_id, "attachments"))
            if spec.attachments is not None
            else None
        )
        return CompiledResponse(response_id, spec, analyses, attachments)

    def local_types(self, spec: GraphSpec) -> dict[str, TypeDef]:
        types: dict[str, TypeDef] = {}
        for name, decl in spec.types.items():
            fields: dict[str, FieldDef] = {}
            for field_name, field in decl.fields.items():
                parsed = parse_type(field.type)
                if isinstance(parsed, TypeParseError):
                    path = ("types", name, "fields", field_name, "type")
                    self.issues.append(CompileIssue(EXPRESSIONS, path, parsed.message))
                    continue
                fields[field_name] = FieldDef(field_name, parsed, field.required)
            types[f"{LOCAL}.{name}"] = TypeDef(f"{LOCAL}.{name}", fields)
        return types
