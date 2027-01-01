"""V007: every tool exists in a declared connector and its input matches the tool's schema."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.tools import BUILTIN_PACKAGE

CODE = "V007"


@lint_rule(CODE, "Every tool exists in a declared connector; its input matches the schema")
def check(context: LintContext) -> list[Diagnostic]:
    connectors = {*context.graph.spec.graph.connectors, BUILTIN_PACKAGE}
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        for use in node.tool_uses():
            path = ("nodes", node_id, *use.path)
            signature = context.env.tools.get(use.tool)
            if signature is None:
                found.append(
                    context.diagnostics.at(
                        CODE,
                        path,
                        f"unknown tool '{use.tool}'",
                        hint="add the connector operation (or a mock with an assumed contract)",
                    )
                )
                continue
            if signature.package not in connectors:
                found.append(
                    context.diagnostics.at(
                        CODE,
                        path,
                        f"tool '{use.tool}' belongs to connector '{signature.package}', "
                        "which is not listed in graph.connectors",
                    )
                )
            if use.inputs is None:
                continue
            input_path = (*path[:-1], "input")
            for name in sorted(use.inputs - set(signature.inputs)):
                found.append(
                    context.diagnostics.at(
                        CODE, (*input_path, name), f"tool '{use.tool}' has no input '{name}'"
                    )
                )
            required = {n for n, f in signature.inputs.items() if f.required}
            for name in sorted(required - use.inputs):
                found.append(
                    context.diagnostics.at(
                        CODE, input_path, f"tool '{use.tool}' needs input '{name}'"
                    )
                )
    return found
