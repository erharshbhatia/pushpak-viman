"""V003: every node is reachable from `entry`, `defaults.on_prompt_expired` or
`defaults.on_human_request` (BFS)."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V003"


@lint_rule(CODE, "Every node is reachable from the entry or the prompt-expiry node")
def check(context: LintContext) -> list[Diagnostic]:
    if context.graph.entry not in context.graph.nodes:
        return []  # no valid entry: V002 reports it
    return [
        context.diagnostics.at(
            CODE, ("nodes", node_id), f"node '{node_id}' is unreachable from the entry"
        )
        for node_id in context.graph.nodes
        if node_id not in context.reachable
    ]
