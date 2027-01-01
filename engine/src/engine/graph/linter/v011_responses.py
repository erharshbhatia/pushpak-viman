"""V011: every response and prompt id exists; template variables are declared; filters are
allowed; `LLM_PHRASED` responses have `evidence` and a `fallback`."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.responses import ResponseMode
from engine.graph.templates import TEMPLATE_ROOTS

CODE = "V011"
JINJA_GLOBALS = frozenset({"range", "dict", "lipsum", "cycler", "joiner", "namespace", "loop"})


@lint_rule(CODE, "Responses and prompts exist; templates are declared and valid")
def check(context: LintContext) -> list[Diagnostic]:
    graph = context.graph
    found = [
        context.diagnostics.at(CODE, issue.path, issue.message)
        for issue in graph.issues
        if issue.code == CODE
    ]
    for node_id, node in graph.spec.nodes.items():
        for ref in node.response_refs():
            if ref.ref not in graph.spec.responses:
                found.append(
                    context.diagnostics.at(
                        CODE, ("nodes", node_id, *ref.path), f"unknown response '{ref.ref}'"
                    )
                )
        for ref in node.prompt_refs():
            if ref.ref not in graph.spec.prompts:
                found.append(
                    context.diagnostics.at(
                        CODE, ("nodes", node_id, *ref.path), f"unknown prompt '{ref.ref}'"
                    )
                )
    for response_id, response in graph.responses.items():
        found.extend(_check_response(context, response_id))
        spec = response.spec
        if spec.mode is ResponseMode.LLM_PHRASED:
            if not spec.evidence:
                found.append(
                    context.diagnostics.at(
                        CODE, ("responses", response_id), "LLM_PHRASED response needs 'evidence'"
                    )
                )
            if not spec.fallback:
                found.append(
                    context.diagnostics.at(
                        CODE, ("responses", response_id), "LLM_PHRASED response needs a 'fallback'"
                    )
                )
            for index, evidence in enumerate(spec.evidence):
                slot = evidence.split(".")[1] if evidence.startswith("ctx.") else None
                if slot is None or slot not in graph.spec.context:
                    found.append(
                        context.diagnostics.at(
                            CODE,
                            ("responses", response_id, "evidence", index),
                            f"evidence '{evidence}' is not a declared ctx path",
                        )
                    )
    return found


def _check_response(context: LintContext, response_id: str) -> list[Diagnostic]:
    graph = context.graph
    found: list[Diagnostic] = []
    for key, analysis in graph.responses[response_id].templates.items():
        path = ("responses", response_id, *key)
        for name in sorted(analysis.root_names - TEMPLATE_ROOTS - JINJA_GLOBALS):
            found.append(
                context.diagnostics.at(CODE, path, f"template reads unknown variable '{name}'")
            )
        for slot in sorted(analysis.ctx_slots - set(graph.spec.context)):
            found.append(
                context.diagnostics.at(CODE, path, f"template reads undeclared ctx.{slot}")
            )
        for name in sorted(analysis.filters - context.env.template_filters):
            found.append(
                context.diagnostics.at(CODE, path, f"template uses unknown filter '{name}'")
            )
    return found
