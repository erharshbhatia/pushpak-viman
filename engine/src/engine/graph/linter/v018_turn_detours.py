"""V018: a `turn` edge from a wait node leads back to the same wait node or to a sink on
every path: the detour may not enter another wait node or loop on its own."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.base import TURN

CODE = "V018"


@lint_rule(CODE, "turn detours return to their wait node or end")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.nodes.items():
        edge = node.edges.get(TURN)
        if edge is None or not node.spec.IS_WAIT:
            continue
        for target in edge.targets:
            problem = _detour_problem(context, node_id, target)
            if problem is not None:
                found.append(
                    context.diagnostics.at(CODE, ("nodes", node_id, "edges", TURN), problem)
                )
    return found


def _detour_problem(context: LintContext, wait_id: str, start: str) -> str | None:
    """DFS from `start`, stopping at the wait node and at sinks."""
    nodes = context.graph.nodes
    on_path: list[str] = []
    done: set[str] = set()

    def visit(node_id: str) -> str | None:
        if node_id == wait_id or node_id not in nodes or nodes[node_id].spec.IS_SINK:
            return None
        if node_id in on_path:
            return f"the turn detour from '{wait_id}' loops through '{node_id}' without returning"
        if node_id in done:
            return None
        if nodes[node_id].spec.IS_WAIT:
            return f"the turn detour from '{wait_id}' enters another wait node '{node_id}'"
        on_path.append(node_id)
        for successor in sorted(context.adjacency[node_id]):
            problem = visit(successor)
            if problem is not None:
                return problem
        on_path.pop()
        done.add(node_id)
        return None

    return visit(start)
