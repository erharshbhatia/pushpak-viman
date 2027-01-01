"""V014: tools used are ready in the target environment (`local` accepts assumed contracts)."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V014"


@lint_rule(CODE, "Tools are ready in the target environment")
def check(context: LintContext) -> list[Diagnostic]:
    target = context.env.target
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        for use in node.tool_uses():
            signature = context.env.tools.get(use.tool)
            if signature is None:
                continue  # V007
            readiness = signature.readiness_in(target)
            if not target.accepts(readiness):
                found.append(
                    context.diagnostics.at(
                        CODE,
                        ("nodes", node_id, *use.path),
                        f"tool '{use.tool}' is {readiness.value} in '{target.value}'",
                    )
                )
    return found
