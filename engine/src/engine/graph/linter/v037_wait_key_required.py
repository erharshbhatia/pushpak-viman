"""V037 (error): a `WAIT_EVENT` that follows an action declaring its source needs a `key`.

An `ACT` that starts status updates registers one reference per run, and a retry loop runs it
again, so several references of the same source are live in one traversal. Without a `key` the
wait cannot tell the current reference from an earlier one and a late callback for the earlier
order would end it. The wait is named when it is reachable from
the `confirmed` edge of an `ACT` that registers its source (the same link V032 checks).
"""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.linter.v032_wait_source_registered import linked_nodes, reachable_waits

CODE = "V037"


@lint_rule(CODE, "A wait on an action's status updates names the reference it waits for")
def check(context: LintContext) -> list[Diagnostic]:
    waits = reachable_waits(context)
    if not waits:
        return []
    linked = linked_nodes(context)
    return [
        context.diagnostics.at(
            CODE,
            ("nodes", node_id, "key"),
            f"node '{node_id}' waits for '{wait.source}' updates but names no `key`, so an "
            "update for an earlier run of the action could end it",
            hint="set `key` to the reference the action returned, e.g. `ctx.order.reference_id`",
        )
        for node_id, wait in waits.items()
        if wait.key is None and node_id in linked.get(wait.source, set())
    ]
