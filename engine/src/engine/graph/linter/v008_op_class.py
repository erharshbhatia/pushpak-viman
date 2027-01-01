"""V008: `FETCH` and `AGENT` use only `READ` tools; `ACT` uses only write tools."""

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.base import ToolAccess

CODE = "V008"


@lint_rule(CODE, "Read nodes use READ tools; ACT uses write tools")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        for use in node.tool_uses():
            signature = context.env.tools.get(use.tool)
            if signature is None:
                continue  # V007
            wants_write = use.access is ToolAccess.WRITE
            if wants_write != signature.op_class.is_write:
                expected = "a write tool" if wants_write else "a READ tool"
                found.append(
                    context.diagnostics.at(
                        CODE,
                        ("nodes", node_id, *use.path),
                        f"{node.NODE_TYPE} node '{node_id}' needs {expected}; "
                        f"'{use.tool}' is {signature.op_class.value}",
                    )
                )
    return found
