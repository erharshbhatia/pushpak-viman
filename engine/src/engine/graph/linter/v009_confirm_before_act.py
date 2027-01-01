"""V009: every `ACT` has an `idempotency_key`; with `requires_confirmation`, every path from
the entry (and the prompt-expiry node) to it passes through the `yes` edge of a `CONFIRM`.

Checked by reachability with every `CONFIRM`'s `yes` edges removed: if the `ACT` is still
reachable, some path skips the confirmation (plain dominance would accept a path through a
`CONFIRM`'s `no` or `timeout` edge).
"""

from engine.graph.analysis.algorithms import reachable
from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.act import ActSpec

CODE = "V009"
CONFIRMED_LABEL = "yes"


@lint_rule(CODE, "ACT has an idempotency key; a CONFIRM's yes edge precedes ACTs that require it")
def check(context: LintContext) -> list[Diagnostic]:
    graph = context.graph
    found: list[Diagnostic] = []
    unconfirmed: set[str] | None = None
    for node_id, node in graph.nodes.items():
        spec = node.spec
        if not isinstance(spec, ActSpec):
            continue
        if spec.idempotency_key is None:
            found.append(
                context.diagnostics.at(
                    CODE, ("nodes", node_id), f"ACT node '{node_id}' has no idempotency_key"
                )
            )
        if not spec.requires_confirmation or node_id not in context.reachable:
            continue
        if unconfirmed is None:
            unconfirmed = reachable(_without_confirmations(context), context.starts)
        if node_id in unconfirmed:
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("nodes", node_id, "requires_confirmation"),
                    f"ACT node '{node_id}' requires confirmation, but a path reaches it without "
                    "passing a CONFIRM node's 'yes' edge",
                )
            )
    return found


def _without_confirmations(context: LintContext) -> dict[str, list[str]]:
    adjacency: dict[str, list[str]] = {}
    for node_id, node in context.graph.nodes.items():
        targets = [
            target
            for label, edge in node.edges.items()
            if not (node.spec.IS_CONFIRMATION and label == CONFIRMED_LABEL)
            for target in edge.targets
            if target in context.graph.nodes
        ]
        adjacency[node_id] = targets
    return adjacency
