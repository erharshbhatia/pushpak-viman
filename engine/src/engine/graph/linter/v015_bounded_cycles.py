"""V015: every cycle passes through a bounded node.

Bounded nodes: a `COLLECT` (it has `max_attempts`), a wait (`WAIT_EVENT`, `WAIT_TIMER`,
`HANDOFF`), or a `BRANCH` whose guard compares a `ctx` value (`<`, `<=`, `>`, `>=`) that some
node in the cycle writes, and leads out of the cycle (a counter check). Removing the bounded
nodes of each strongly connected component must leave no cycle.
"""

from engine.graph.analysis.algorithms import cyclic_components, induced
from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule

CODE = "V015"


@lint_rule(CODE, "Every cycle passes through a bounded node")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for component in cyclic_components(context.adjacency):
        members = set(component)
        unbounded = [n for n in component if not _is_bounded(context, n, members)]
        for cycle in cyclic_components(induced(context.adjacency, unbounded)):
            first = sorted(cycle)[0]
            listing = ", ".join(sorted(cycle))
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("nodes", first),
                    f"unbounded cycle through {listing}",
                    hint="route the loop through a COLLECT, a wait, or a counter-checking BRANCH",
                )
            )
    return found


def _is_bounded(context: LintContext, node_id: str, component: set[str]) -> bool:
    node = context.graph.nodes[node_id]
    spec = node.spec
    if spec.COUNTS_AS_BOUND or spec.IS_WAIT:
        return True
    if not spec.BOUNDS_BY_GUARD:
        return False
    written = _slots_written_in(context, component)
    for edge in node.edges.values():
        for branch in edge.branches:
            if branch.guard is None or branch.target in component:
                continue
            for path in branch.guard.analysis.compared_paths:
                if len(path) > 1 and path[0] == "ctx" and str(path[1]) in written:
                    return True
    return False


def _slots_written_in(context: LintContext, component: set[str]) -> set[str]:
    written: set[str] = set()
    for node_id in component:
        spec = context.graph.nodes[node_id].spec
        for label in spec.edges:
            written |= spec.writes(label, context.facts)
    return written
