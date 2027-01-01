"""V010: every node whose condition can be `UNKNOWN` has an `unknown` edge; every policy
defines `on_unknown`.

A condition (edge guard, `switch`, node `guard`) can be `UNKNOWN` when it reads a `ctx`
slot with a declared `freshness` that may be stale there (a pause happened since it was
written), or when it uses `UNKNOWN` or a function that can return it (`first`, `last`,
`pct_change`, …). Only `is_fresh(…)` protects a read against staleness: `has(…)` of a stale
value is `false`, not `UNKNOWN`. Unwritten slots are V006's to report.
"""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.linter.sites import GraphSite, node_sites
from engine.graph.spec.nodes.base import ExprKind

CODE = "V010"
UNKNOWN_LABEL = "unknown"


@lint_rule(CODE, "Conditions that can be UNKNOWN have an unknown edge; policies define on_unknown")
def check(context: LintContext) -> list[Diagnostic]:
    found = [
        context.diagnostics.at(
            CODE, ("policies", policy_id), f"policy '{policy_id}' has no on_unknown"
        )
        for policy_id, policy in context.graph.spec.policies.items()
        if policy.on_unknown is None
    ]
    reported: set[str] = set()
    for site in node_sites(context.graph):
        node_id = site.node_id
        if (
            node_id is None
            or site.kind is not ExprKind.CONDITION
            or node_id in reported
            or node_id not in context.reachable
            or UNKNOWN_LABEL in context.graph.nodes[node_id].edges
        ):
            continue
        reason = _unknown_reason(context, site, node_id)
        if reason is not None:
            reported.add(node_id)
            found.append(
                context.diagnostics.at(
                    CODE,
                    site.path,
                    f"condition of '{node_id}' can be UNKNOWN ({reason}) but the node has no "
                    "'unknown' edge",
                )
            )
    return found


def _unknown_reason(context: LintContext, site: GraphSite, node_id: str) -> str | None:
    analysis = site.expr.analysis
    if analysis.may_be_unknown:
        return "it uses UNKNOWN or a function that can return it"
    flow = context.dataflow
    stale = (
        flow.stale_after(node_id, site.after_label)
        if site.after_label is not None
        else flow.stale_in[node_id]
    )
    for ref in analysis.reads_of("ctx"):
        if not ref.fresh_guarded and len(ref.path) > 1 and str(ref.path[1]) in stale:
            return f"ctx.{ref.path[1]} has a freshness limit and may be stale here"
    return None
