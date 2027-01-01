"""V041 (warning): a question skips with a carried value that a confirmed write reads.

An `ACT` with `requires_confirmation` states what it is about to do before it does it. When a
question whose saved slot that `ACT` reads directly (an `input` or its `idempotency_key`) is set to
`mode: skip`, the customer never sees the carried value before the confirmation; `mode: confirm`
shows it. The graph still runs (warnings never block).
"""

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.nodes.act import ActSpec
from engine.graph.spec.nodes.prefill import SKIP_MODE, WhenKnownSpec

CODE = "V041"


@lint_rule(CODE, "A question does not skip a value a confirmed write reads")
def check(context: LintContext) -> list[Diagnostic]:
    confirmed = _slots_read_by_confirmed_writes(context)
    found: list[Diagnostic] = []
    for node_id, node in context.graph.nodes.items():
        when = getattr(node.spec, "when_known", None)
        save_as = getattr(node.spec, "save_as", None)
        if not isinstance(when, WhenKnownSpec) or not isinstance(save_as, str):
            continue
        slot = ctx_slot(save_as)
        writers = confirmed.get(slot)
        if when.mode != SKIP_MODE or not writers:
            continue
        found.append(
            context.diagnostics.at(
                CODE,
                ("nodes", node_id, "when_known", "mode"),
                f"node '{node_id}' skips a carried '{slot}', which the confirmed write "
                f"'{writers[0]}' reads: the customer would not see the value before confirming",
                severity=Severity.WARNING,
                hint="use `mode: confirm` so the customer sees the carried value",
            )
        )
    return found


def _slots_read_by_confirmed_writes(context: LintContext) -> dict[str, list[str]]:
    read: dict[str, list[str]] = {}
    for node_id, node in context.graph.nodes.items():
        if not isinstance(node.spec, ActSpec) or not node.spec.requires_confirmation:
            continue
        for key, expr in node.exprs.items():
            if not (key.startswith("input.") or key == "idempotency_key"):
                continue
            for reference in expr.analysis.reads_of("ctx"):
                if len(reference.path) > 1:
                    read.setdefault(str(reference.path[1]), []).append(node_id)
    return read
