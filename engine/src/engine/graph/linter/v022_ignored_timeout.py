"""V022 (warning): a node sets the common `timeout`, which its node type ignores.

Only node types whose executor reads `timeout` use it (`USES_TIMEOUT`): `FETCH` and `ACT`
(a deadline for the tool call; a slow call ends on `error` or `unknown`) and `WAIT_EVENT`
(the wait's deadline, followed by its `timeout` edge). On any other node the field does
nothing, which the audit found authors do not expect. A question's expiry is set by
`prompt_ttl` and followed by the node's `timeout` edge (graph-format §6.1).
"""

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V022"


@lint_rule(CODE, "A timeout is set only where the node type uses it")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        if node.timeout is None or node.USES_TIMEOUT:
            continue
        hint = (
            "remove it; to end the question after a while, set prompt_ttl and add a 'timeout' edge"
            if node.ASKS_QUESTION
            else "remove it (timeouts apply to FETCH, ACT, AGENT and WAIT_EVENT nodes)"
        )
        found.append(
            context.diagnostics.at(
                CODE,
                ("nodes", node_id, "timeout"),
                f"node '{node_id}' sets a timeout, but a {node.NODE_TYPE} node ignores it: "
                "nothing happens when it passes",
                severity=Severity.WARNING,
                hint=hint,
            )
        )
    return found
