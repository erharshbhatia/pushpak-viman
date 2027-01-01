"""V016: each node declares exactly the edge labels its type requires, plus only allowed
optional ones (graph-format §6.3). `error`, `timeout`, `unknown` are allowed on any non-sink
node; `skip` is required with a node `guard` and allowed only then; sinks have no edges."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.base import COMMON_LABELS, SKIP

CODE = "V016"


@lint_rule(CODE, "Nodes declare exactly the edge labels their type allows")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    at = context.diagnostics.at
    for node_id, node in context.graph.spec.nodes.items():
        kind = node.NODE_TYPE
        if node.IS_SINK:
            if node.edges:
                found.append(
                    at(
                        CODE,
                        ("nodes", node_id, "edges"),
                        f"{kind} node '{node_id}' is a sink and has no edges",
                    )
                )
            continue
        policy = node.edge_policy(context.facts)
        for label in sorted(policy.required - set(node.edges)):
            found.append(
                at(
                    CODE,
                    ("nodes", node_id, "edges", label),
                    f"{kind} node '{node_id}' is missing required edge label '{label}'",
                    hint=policy.hints.get(label),
                )
            )
        if node.guard is not None and SKIP not in node.edges:
            found.append(
                at(
                    CODE,
                    ("nodes", node_id, "edges", SKIP),
                    f"node '{node_id}' has a guard, so it needs a '{SKIP}' edge",
                )
            )
        for label in node.edges:
            allowed = (
                policy.allows(label)
                or label in COMMON_LABELS
                or (label == SKIP and node.guard is not None)
            )
            if not allowed:
                found.append(
                    at(
                        CODE,
                        ("nodes", node_id, "edges", label),
                        f"{kind} node '{node_id}' does not allow edge label '{label}'",
                    )
                )
    return found
