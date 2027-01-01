"""V024 (warning): a `business_error.<CODE>` edge names a code no called tool declares.

Connector operations declare the business error codes they may return
(`ToolSignature.business_errors`). A label whose code none of the node's tools declares is most
likely a typo (`business_error.NOT_FUOND`): the edge is never taken and the case falls to `error`.
Checked only when at least one of the node's tools declares codes; tools that declare none ("not
declared") are not checked, so graphs that validate today are never refused.
"""

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.fetch import BUSINESS_ERROR_PREFIX

CODE = "V024"


@lint_rule(CODE, "Business error edges name a code the called tools declare")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        labels = [label for label in node.edges if label.startswith(BUSINESS_ERROR_PREFIX)]
        if not labels:
            continue
        declared: set[str] = set()
        for use in node.tool_uses():
            signature = context.env.tools.get(use.tool)
            if signature is not None:
                declared |= signature.business_errors
        if not declared:
            continue
        for label in labels:
            code = label.removeprefix(BUSINESS_ERROR_PREFIX)
            if code in declared:
                continue
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("nodes", node_id, "edges", label),
                    f"node '{node_id}' routes on business error '{code}', which none of its "
                    "tools declares, so this edge is never taken",
                    severity=Severity.WARNING,
                    hint=f"use one of the declared codes: {', '.join(sorted(declared))}",
                )
            )
    return found
