"""V045 (error): an `AGENT` tool's `bind` names an argument the tool does not have, or gives it
a value (a typed read path or a literal) that cannot fit the argument's type.

Either would make every call of the tool fail at run time, where only the model would see it.
"""

from collections.abc import Iterator

from engine.expr.port import OperandKind
from engine.graph.compiled import site_key
from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.expression_types import path_text, source_text, whole_operand
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.spec.nodes.agent import AgentSpec, BoundTool, bind_path
from engine.graph.tools import ToolSignature
from engine.graph.type_fit import LITERAL_WORDS, describe, literal_fits, type_fits

CODE = "V045"


@lint_rule(CODE, "AGENT tool bindings name the tool's inputs and fit their types")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        if not isinstance(node, AgentSpec):
            continue
        for index, entry in enumerate(node.tools):
            if not isinstance(entry, BoundTool):
                continue
            signature = context.env.tools.get(entry.tool)
            if signature is None:
                continue  # V007
            for path, message in _problems(context, node_id, index, entry, signature):
                found.append(
                    context.diagnostics.at(
                        CODE,
                        ("nodes", node_id, *path),
                        message,
                        hint=f"inputs of '{entry.tool}': {', '.join(signature.inputs) or 'none'}",
                    )
                )
    return found


def _problems(
    context: LintContext, node_id: str, index: int, entry: BoundTool, signature: ToolSignature
) -> Iterator[tuple[YamlPath, str]]:
    exprs = context.graph.nodes[node_id].exprs
    for name in entry.bind:
        path: YamlPath = (*bind_path(index), name)
        declared = signature.inputs.get(name)
        if declared is None:
            yield path, f"tool '{entry.tool}' has no input '{name}'"
            continue
        expr = exprs.get(site_key(path))
        if expr is None:
            continue  # V005
        expected = declared.type
        operand = whole_operand(expr)
        given: str | None = None
        if operand.kind is OperandKind.PATH and operand.path is not None:
            actual = context.expression_types.of_path(operand.path)
            if actual is not None and type_fits(actual, expected) is False:
                given = f"{path_text(operand.path)} is {describe(actual)}"
        elif literal_fits(operand.kind, operand.text, expected) is False:
            given = f"{source_text(expr)} is {LITERAL_WORDS[operand.kind]}"
        if given is not None:
            yield path, f"input '{name}' of {entry.tool} is {describe(expected)}, but {given}"
