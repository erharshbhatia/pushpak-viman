"""V038: `defaults.on_human_request` names a node of the root graph that reaches
a sink; only root graphs declare it. A warning when no `HANDOFF` (or subgraph call that may
hold one) is reachable from it: the request would be accepted without reaching a person."""

from engine.graph.analysis.algorithms import reachable
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V038"
PATH = ("defaults", "on_human_request")


@lint_rule(CODE, "The human-request node exists, reaches a sink and leads to a person")
def check(context: LintContext) -> list[Diagnostic]:
    spec = context.graph.spec
    target = spec.defaults.on_human_request if spec.defaults is not None else None
    if target is None:
        return []
    at = context.diagnostics.at
    if not spec.is_root:
        return [at(CODE, PATH, "only a ROOT graph declares defaults.on_human_request")]
    if target not in spec.nodes:
        return [at(CODE, PATH, f"node '{target}' does not exist")]
    if target not in context.reaches_sink:
        return [at(CODE, PATH, f"node '{target}' cannot reach a sink")]
    after = reachable(context.adjacency, [target])
    if any(spec.nodes[n].NODE_TYPE in ("HANDOFF", "SUBGRAPH") for n in after if n in spec.nodes):
        return []
    return [
        at(
            CODE,
            PATH,
            f"no HANDOFF is reachable from node '{target}': a request for a person would be "
            "accepted without reaching one",
            severity=Severity.WARNING,
            hint="lead the node to a HANDOFF (or to a subgraph that hands off)",
        )
    ]
