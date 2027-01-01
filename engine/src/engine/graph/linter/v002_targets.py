"""V002: every edge target (and the entry) is a node in this graph."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V002"


@lint_rule(CODE, "Every edge target is a node in this graph")
def check(context: LintContext) -> list[Diagnostic]:
    graph = context.graph
    found: list[Diagnostic] = []
    if graph.entry not in graph.nodes:
        found.append(
            context.diagnostics.at(CODE, ("entry",), f"entry node '{graph.entry}' does not exist")
        )
    for node_id, node in graph.nodes.items():
        for label, index, target in node.spec.edge_targets():
            if target in graph.nodes:
                continue
            path = ("nodes", node_id, "edges", label, *((index, "to") if index is not None else ()))
            found.append(
                context.diagnostics.at(
                    CODE, path, f"edge '{label}' of '{node_id}' points to unknown node '{target}'"
                )
            )
    return found
