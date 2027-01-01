"""V032 (warning): a `WAIT_EVENT` waits on a source no `ACT` before it registers.

An event reaches a waiting traversal only through a correlation an `ACT` registered for the
wait's `source`: its explicit `correlate.source`, or, without one, a status update its tool
declares (`ToolSignature.callbacks`). Registration happens only on `confirmed`, so a wait counts
as linked when it is reachable from the `confirmed` edge of such an `ACT` that is itself
reachable from the entry. A wait with no such `ACT` can only be answered by a correlation
made elsewhere (another graph, a parent graph), so it most likely times out. A warning, never
an error: the parent-graph case is legitimate.
"""

from engine.graph.analysis.algorithms import reachable
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.wait_event import WaitEventSpec
from engine.graph.tools import ToolCatalog

CODE = "V032"


@lint_rule(CODE, "A status-update wait follows an action that links its source")
def check(context: LintContext) -> list[Diagnostic]:
    waits = reachable_waits(context)
    if not waits:
        return []
    linked = linked_nodes(context)
    found: list[Diagnostic] = []
    for node_id, wait in waits.items():
        if node_id in linked.get(wait.source, set()):
            continue
        found.append(
            context.diagnostics.at(
                CODE,
                ("nodes", node_id, "source"),
                f"node '{node_id}' waits for '{wait.source}' events, but no action before it "
                "links that source, so no event can reach this wait",
                severity=Severity.WARNING,
                hint="put the action that starts these updates before the wait (its tool "
                "declares them), or give that action `correlate: {source, key}`",
            )
        )
    return found


def reachable_waits(context: LintContext) -> dict[str, WaitEventSpec]:
    return {
        node_id: node
        for node_id, node in context.graph.spec.nodes.items()
        if isinstance(node, WaitEventSpec) and node_id in context.reachable
    }


def linked_nodes(context: LintContext) -> dict[str, set[str]]:
    """Per event source, the nodes reachable from the `confirmed` edge of an `ACT` (itself
    reachable from the entry) that registers that source."""
    linked: dict[str, set[str]] = {}
    for act_id, node in context.graph.spec.nodes.items():
        if not isinstance(node, ActSpec) or act_id not in context.reachable:
            continue
        confirmed = context.graph.nodes[act_id].edges.get("confirmed")
        if confirmed is None:
            continue
        after = reachable(context.adjacency, confirmed.targets)
        for source in registered_sources(node, context.env.tools):
            linked.setdefault(source, set()).update(after)
    return linked


def registered_sources(node: ActSpec, tools: ToolCatalog) -> frozenset[str]:
    """The sources an `ACT` registers: its explicit `correlate`, else its tool's callbacks."""
    if node.correlate is not None:
        return frozenset({node.correlate.source})
    signature = tools.get(node.tool)
    if signature is None:
        return frozenset()
    return frozenset(callback.source for callback in signature.callbacks)
