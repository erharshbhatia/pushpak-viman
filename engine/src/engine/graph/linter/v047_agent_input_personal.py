"""V047 (error): an `AGENT` node's `input` hands personal data to the model.

Personal is: a slot declared `pii` (or a copy of one), the customer's contact address, and a
connector field marked as personal, also inside a whole record. Tool results are redacted
before the model reads them; what the graph passes in must be held to the same rule.
"""

from engine.graph.analysis.provenance import (
    Path,
    is_passed_on,
    personal_path,
    personal_slots,
    yielded_paths,
)
from engine.graph.compiled import site_key
from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.expression_types import path_text
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.agent import AgentSpec
from engine.graph.typecheck import personal_fields

CODE = "V047"
HINT = "leave it out, or pass only the fields the investigation needs"


@lint_rule(CODE, "AGENT inputs hold no personal data")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    # A slot computed from a record is taken at its declaration: naming it is how an author
    # says that nothing personal is left in it.
    personal = personal_slots(
        context.graph, lambda path, expr: _typed(context, path, inside=is_passed_on(expr))
    )
    for node_id, node in context.graph.nodes.items():
        if not isinstance(node.spec, AgentSpec):
            continue
        for name in node.spec.input:
            expr = node.exprs.get(site_key(("input", name)))
            if expr is None:
                continue  # V005
            for read in dict.fromkeys(yielded_paths(expr)):
                why = personal_path(read, personal) or _typed(context, read)
                if why is None:
                    continue
                found.append(
                    context.diagnostics.at(
                        CODE,
                        ("nodes", node_id, "input", name),
                        f"{path_text(read)} would give the model personal data: {why}",
                        hint=HINT,
                    )
                )
    return found


def _typed(context: LintContext, path: Path, *, inside: bool = True) -> str | None:
    """Personal by the connector's own marks. A whole record counts by default, also when the
    expression only computes from it: what it leaves in is not known here."""
    base = context.expression_types.of_path(path[:2])
    if base is None:
        return None
    fields = personal_fields(base, path[2:], context.types, inside=inside)
    return f"{', '.join(fields)} marked personal by the connector" if fields else None
