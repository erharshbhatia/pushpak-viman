"""V019 (warning): a `BRANCH` `switch` case its value can never take.

The switch value becomes the edge label (`as_label`: text as is, booleans as `true`/`false`,
integers in digits); an unmatched value follows `default`. When the switch reads a path whose
declared type is an enum, `bool` or `int`, a case label outside those values is dead: a typo
such as `PAYED` for `PAID` silently sends every `PAID` to `default`.
"""

import re

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.expression_types import path_text
from engine.graph.linter.registry import lint_rule
from engine.graph.spec.nodes.base import COMMON_LABELS, SKIP
from engine.graph.spec.nodes.branch import DEFAULT, BranchSpec
from engine.graph.types import EnumType, PrimitiveType, TypeRef

CODE = "V019"
NOT_CASES = frozenset({DEFAULT, SKIP, *COMMON_LABELS})
_INTEGER = re.compile(r"^-?[0-9]+$")


@lint_rule(CODE, "Switch cases are values the switch can take")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for node_id, node in context.graph.spec.nodes.items():
        if not isinstance(node, BranchSpec) or node.switch is None:
            continue
        compiled = context.graph.nodes[node_id].exprs.get("switch")
        whole = compiled.analysis.whole if compiled is not None else None
        if whole is None or whole.path is None:
            continue
        declared = context.expression_types.of_path(whole.path)
        if declared is None:
            continue
        for label in sorted(set(node.edges) - NOT_CASES):
            values = _impossible(label, declared)
            if values is not None:
                found.append(
                    context.diagnostics.at(
                        CODE,
                        ("nodes", node_id, "edges", label),
                        f"case '{label}' can never match: {path_text(whole.path)} is {values}",
                        severity=Severity.WARNING,
                        hint="use one of those values, or remove the case "
                        "(values without a case follow 'default')",
                    )
                )
    return found


def _impossible(label: str, declared: TypeRef) -> str | None:
    """How to describe the values `declared` can take when `label` is not one of them."""
    match declared:
        case EnumType(values=values) if label not in values:
            return f"one of {', '.join(values)}"
        case PrimitiveType(name="bool") if label not in ("true", "false"):
            return "true or false"
        case PrimitiveType(name="int") if not _INTEGER.match(label):
            return "a whole number"
        case _:
            return None
