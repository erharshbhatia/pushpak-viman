"""V006: every `ctx` path is declared, and written on every path before it is read.

Reads inside `has(…)` / `is_fresh(…)`, or in a branch a `has(…)` protects, are exempt
(they cannot fail on absence). Expressions on a node's edges see that edge label's writes;
a `DECIDE` node's policy is read at the node.

A `SUBGRAPH` input that is exactly an accepted start-input slot (`input: {x: ctx.<slot>}`) is exempt
too: a start input may be absent, and the executor passes a plain path's fact only when it is
present and fresh, so the carried value reaches the subgraph's question with its provenance (the
subgraph reads `input.x` as UNKNOWN when it was not given).
"""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.linter.sites import GraphSite, all_sites, node_sites, policy_sites
from engine.graph.spec.common import ctx_slot

CODE = "V006"


@lint_rule(CODE, "Every ctx path is declared and written before it is read")
def check(context: LintContext) -> list[Diagnostic]:
    return [*_undeclared(context), *_unassigned(context)]


def _undeclared(context: LintContext) -> list[Diagnostic]:
    declared = context.graph.spec.context
    found: list[Diagnostic] = []
    for site in all_sites(context.graph):
        for ref in site.expr.analysis.reads_of("ctx"):
            if len(ref.path) > 1 and str(ref.path[1]) not in declared:
                found.append(
                    context.diagnostics.at(
                        CODE, site.path, f"ctx.{ref.path[1]} is not declared in 'context'"
                    )
                )
    for node_id, node in context.graph.spec.nodes.items():
        for path, target in node.write_targets():
            if ctx_slot(target) not in declared:
                found.append(
                    context.diagnostics.at(
                        CODE, ("nodes", node_id, *path), f"{target} is not declared in 'context'"
                    )
                )
    return found


def _unassigned(context: LintContext) -> list[Diagnostic]:
    graph = context.graph
    found: list[Diagnostic] = []
    for site in node_sites(graph):
        if site.node_id is None or site.node_id not in context.reachable:
            continue
        found.extend(_check_site(context, site, site.node_id))
    for node_id, node in graph.nodes.items():
        policy_ref = node.spec.policy_ref()
        policy = graph.policies.get(policy_ref.ref) if policy_ref else None
        if policy is None or node_id not in context.reachable:
            continue
        for site in policy_sites(policy):
            found.extend(
                _check_site(context, site, node_id, report_at=("nodes", node_id, "policy"))
            )
    return found


def _check_site(
    context: LintContext,
    site: GraphSite,
    node_id: str,
    *,
    report_at: tuple[str, ...] | None = None,
) -> list[Diagnostic]:
    flow = context.dataflow
    declared = context.graph.spec.context
    assigned = (
        flow.assigned_after(node_id, site.after_label)
        if site.after_label is not None
        else flow.assigned_in[node_id]
    )
    found: list[Diagnostic] = []
    reported: set[str] = set()
    if _passes_an_accepted_slot(context, site, node_id):
        return []
    for ref in site.expr.analysis.reads_of("ctx"):
        if ref.guarded or len(ref.path) < 2:
            continue
        slot = str(ref.path[1])
        if slot in declared and slot not in assigned and slot not in reported:
            reported.add(slot)
            where = f"policy {site.path[1]!r} at node '{node_id}'" if report_at else f"'{node_id}'"
            found.append(
                context.diagnostics.at(
                    CODE,
                    report_at or site.path,
                    f"ctx.{slot} is read by {where} but is not written on every path before it",
                    hint="write it on every path first, or guard the read with has(ctx."
                    + slot
                    + ")",
                )
            )
    return found


def _passes_an_accepted_slot(context: LintContext, site: GraphSite, node_id: str) -> bool:
    """A `SUBGRAPH` input given as a plain read of an accepted slot, into an optional input:
    the executor passes the fact only when present (D3). A `required` input still
    needs the slot written first."""
    spec = context.graph.spec
    path = site.expr.analysis.simple_path
    ref_site = context.graph.nodes[node_id].spec.subgraph_ref()
    if not (
        spec.accepts
        and ref_site is not None
        and site.path[2:3] == ("input",)
        and len(site.path) == 4
        and path is not None
        and len(path) == 2
        and path[0] == "ctx"
        and str(path[1]) in set(spec.accepted_slots().values())
    ):
        return False
    summary = context.subgraphs.summary(ref_site.ref)
    interface = summary.interface if summary is not None else None
    declared = interface.inputs.get(str(site.path[3])) if interface is not None else None
    return declared is not None and not declared.required
