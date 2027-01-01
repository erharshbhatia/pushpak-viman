"""Every compiled expression of a graph with its absolute YAML path (for the rules)."""

from collections.abc import Iterator
from dataclasses import dataclass

from engine.expr.port import CompiledExpr
from engine.graph.compiled import CompiledGraph, CompiledPolicy
from engine.graph.positions import YamlPath
from engine.graph.spec.nodes.base import ExprKind


@dataclass(frozen=True, slots=True)
class GraphSite:
    path: YamlPath
    expr: CompiledExpr
    kind: ExprKind
    node_id: str | None = None
    after_label: str | None = None


def node_sites(graph: CompiledGraph) -> Iterator[GraphSite]:
    for node_id, node in graph.nodes.items():
        for compiled in node.sites:
            if compiled.expr is None:
                continue
            site = compiled.site
            yield GraphSite(
                ("nodes", node_id, *site.path), compiled.expr, site.kind, node_id, site.after_label
            )


def policy_sites(policy: CompiledPolicy) -> Iterator[GraphSite]:
    base: YamlPath = ("policies", policy.id)
    for index, rule in enumerate(policy.rules):
        if rule.when is not None:
            yield GraphSite((*base, "rules", index, "when"), rule.when, ExprKind.CONDITION)
        for key, expr in rule.then.items():
            yield GraphSite((*base, "rules", index, "then", key), expr, ExprKind.VALUE)
    for key, expr in (policy.on_unknown or {}).items():
        yield GraphSite((*base, "on_unknown", key), expr, ExprKind.VALUE)


def all_sites(graph: CompiledGraph) -> Iterator[GraphSite]:
    yield from node_sites(graph)
    for policy in graph.policies.values():
        yield from policy_sites(policy)
    for response in graph.responses.values():
        if response.attachments is not None:
            yield GraphSite(
                ("responses", response.id, "attachments"), response.attachments, ExprKind.VALUE
            )
