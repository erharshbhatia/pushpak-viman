"""V004: every node can reach a sink, `COMPLETE` or `FAIL` (reverse BFS from sinks)."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V004"


@lint_rule(CODE, "Every node can reach a sink")
def check(context: LintContext) -> list[Diagnostic]:
    return [
        context.diagnostics.at(
            CODE, ("nodes", node_id), f"node '{node_id}' cannot reach a COMPLETE or FAIL node"
        )
        for node_id in context.graph.nodes
        if node_id not in context.reaches_sink
    ]
