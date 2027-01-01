"""V012: every `SUBGRAPH` pins a version, names an existing subgraph, passes its inputs, has
an edge for each of its outcomes, and no graph references itself transitively."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.common import GRAPH_REF
from engine.graph.spec.manifest import GraphKind
from engine.graph.spec.nodes.subgraph import SubgraphSpec
from engine.graph.subgraphs import SubgraphResolver

CODE = "V012"


@lint_rule(CODE, "SUBGRAPH nodes pin versions, cover outcomes, and never recurse")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        ref_site = node.subgraph_ref()
        if ref_site is None:
            continue
        path = ("nodes", node_id, *ref_site.path)
        ref = ref_site.ref
        if not GRAPH_REF.match(ref):
            found.append(
                context.diagnostics.at(
                    CODE, path, f"subgraph reference '{ref}' must pin a version: '<id>@<version>'"
                )
            )
            continue
        summary = context.subgraphs.summary(ref)
        if summary is None:
            found.append(context.diagnostics.at(CODE, path, f"unknown subgraph '{ref}'"))
            continue
        if summary.kind is not GraphKind.SUBGRAPH or summary.interface is None:
            found.append(context.diagnostics.at(CODE, path, f"'{ref}' is not a subgraph"))
            continue
        for outcome in sorted(summary.outcomes - set(node.edges)):
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("nodes", node_id, "edges"),
                    f"SUBGRAPH node '{node_id}' has no edge for outcome '{outcome}' of '{ref}'",
                )
            )
        given = frozenset(node.input) if isinstance(node, SubgraphSpec) else frozenset()
        declared = summary.interface.inputs
        for name in sorted(given - set(declared)):
            found.append(
                context.diagnostics.at(
                    CODE, ("nodes", node_id, "input", name), f"'{ref}' has no input '{name}'"
                )
            )
        for name in sorted(n for n, f in declared.items() if f.required and n not in given):
            found.append(
                context.diagnostics.at(
                    CODE, ("nodes", node_id, "input"), f"'{ref}' needs input '{name}'"
                )
            )
        if _reaches(context.subgraphs, ref, context.graph.spec.ref):
            found.append(
                context.diagnostics.at(
                    CODE,
                    path,
                    f"'{ref}' leads back to '{context.graph.spec.ref}' (recursive subgraphs)",
                )
            )
    return found


def _reaches(resolver: SubgraphResolver, start: str, target: str) -> bool:
    seen: set[str] = set()
    stack = [start]
    while stack:
        ref = stack.pop()
        if ref == target:
            return True
        if ref in seen:
            continue
        seen.add(ref)
        summary = resolver.summary(ref)
        if summary is not None:
            stack.extend(summary.subgraph_refs)
    return False
