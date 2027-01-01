"""V020 (warning): a policy rule sets something its `output` does not declare, or a value that
does not fit the output's type.

- A `then` (or `on_unknown`) key that is not in `output` is dead data: a column left behind
  when an output was renamed or removed. Checked only when the policy declares outputs.
- A literal `then` value outside its output's type: `'APROVED'` for `enum[APPROVED, REJECTED]`,
  `'yes'` for a `bool`. A read path is checked the same way against its declared type.
"""

from collections.abc import Iterator, Mapping

from engine.expr.port import CompiledExpr, OperandKind
from engine.graph.compiled import CompiledPolicy
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.expression_types import path_text, source_text, whole_operand
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.type_fit import LITERAL_WORDS, describe, literal_fits, type_fits
from engine.graph.types import EnumType, TypeRef

CODE = "V020"


@lint_rule(CODE, "Policy rules set declared outputs with fitting values")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for policy in context.graph.policies.values():
        declared = {
            name: parsed
            for name, field in policy.spec.output.items()
            if (parsed := context.expression_types.parse(field.type)) is not None
        }
        for path, who, values in _assignments(policy):
            for key, expr in values.items():
                problem = _problem(context, policy, who, key, expr, declared)
                if problem is not None:
                    message, hint = problem
                    found.append(
                        context.diagnostics.at(
                            CODE, (*path, key), message, severity=Severity.WARNING, hint=hint
                        )
                    )
    return found


def _assignments(
    policy: CompiledPolicy,
) -> Iterator[tuple[YamlPath, str, Mapping[str, CompiledExpr]]]:
    base: YamlPath = ("policies", policy.id)
    for index, rule in enumerate(policy.rules):
        yield (*base, "rules", index, "then"), f"rule '{rule.id}'", rule.then
    if policy.on_unknown is not None:
        yield (*base, "on_unknown"), "on_unknown", policy.on_unknown


def _problem(
    context: LintContext,
    policy: CompiledPolicy,
    who: str,
    key: str,
    expr: CompiledExpr,
    declared: Mapping[str, TypeRef],
) -> tuple[str, str] | None:
    outputs = policy.spec.output
    if outputs and key not in outputs:
        return (
            f"{who} of policy '{policy.id}' sets '{key}', which is not one of its outputs "
            f"({', '.join(outputs)})",
            "remove it, or declare it under the policy's output",
        )
    expected = declared.get(key)
    if expected is None:
        return None
    operand = whole_operand(expr)
    if operand.kind is OperandKind.PATH and operand.path is not None:
        actual = context.expression_types.of_path(operand.path)
        if actual is None or type_fits(actual, expected) is not False:
            return None
        shown = f"{path_text(operand.path)} ({describe(actual)})"
    elif literal_fits(operand.kind, operand.text, expected) is False:
        shown = f"{source_text(expr)} ({LITERAL_WORDS[operand.kind]})"
    else:
        return None
    hint = (
        f"use one of the values in quotes, e.g. '{expected.values[0]}'"
        if isinstance(expected, EnumType)
        else f"use {describe(expected)}"
    )
    return (
        f"{who} of policy '{policy.id}' sets {key} to {shown}, but {key} is {describe(expected)}",
        hint,
    )
