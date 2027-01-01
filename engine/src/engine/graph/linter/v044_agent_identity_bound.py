"""V044 (error): an `AGENT` tool whose identity inputs are not all bound.

A read's `identity_inputs` say whose data it returns. The model reads the customer's text and
the tools' results, and either may hold instructions, so the model must never choose them: the
workflow fixes each one with `bind`, from what it has already established.
"""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.agent import AgentSpec, BoundTool, tool_name

CODE = "V044"


@lint_rule(CODE, "AGENT tools have every identity input bound")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        if not isinstance(node, AgentSpec):
            continue
        for index, entry in enumerate(node.tools):
            name = tool_name(entry)
            signature = context.env.tools.get(name)
            if signature is None or signature.op_class.is_write:
                continue  # V007, V008
            bound = entry.bind if isinstance(entry, BoundTool) else {}
            missing = [field for field in signature.identity_inputs if field not in bound]
            if not missing:
                continue
            needed = ", ".join(f"{field}: <expression>" for field in signature.identity_inputs)
            found.append(
                context.diagnostics.at(
                    CODE,
                    ("nodes", node_id, "tools", index),
                    f"the model could choose whose data '{name}' reads: "
                    f"{', '.join(missing)} not bound",
                    hint=f"fix it from the workflow: {{tool: {name}, bind: {{{needed}}}}}",
                )
            )
    return found
