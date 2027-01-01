"""V023 (warning): an expression that compiles but uses a value of the wrong type.

As far as declared types reach (`expression_types.py`; there is no CEL type checker):
- `count()` and `size()` of a value that is not a list, a map or text (`count(ctx.account)`
  counts the fields of one record);
- `first()`, `last()`, `sort_by()` of a value that is not a list (it fails when it runs);
- `==`, `!=`, `<`, `<=`, `>`, `>=` between a typed read path and a literal of another kind:
  a list compared with `'one'`, a number with text, an enum with a value outside it. Such a
  comparison is never true (or fails when it runs).

Path-to-path comparisons and results of operators or calls are not checked.
"""

from collections.abc import Iterator

from engine.expr.port import CallFact, Comparison, ExprAnalysis, Operand, OperandKind
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.expression_types import OperandTypes, path_text
from engine.graph.linter.registry import lint_rule
from engine.graph.linter.sites import all_sites
from engine.graph.type_fit import LITERAL_WORDS, Shape, describe, literal_fits, shape_of
from engine.graph.types import EnumType

CODE = "V023"
HINT = "use a value of the field's declared type (see the slot or type under Settings)"
COUNTED = frozenset({Shape.LIST, Shape.MAP, Shape.TEXT})
LIST_FUNCTIONS = frozenset({"first", "last", "sort_by"})
COUNT_FUNCTIONS = frozenset({"count", "size"})
UNORDERED = frozenset({Shape.LIST, Shape.MAP, Shape.RECORD, Shape.BOOL})
"""Enums are text at runtime, so `<` orders them as text: not reported."""
ORDERING = frozenset({"<", "<=", ">", ">="})


@lint_rule(CODE, "Expressions call and compare values of fitting types")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for site in all_sites(context.graph):
        for message in type_problems(site.expr.analysis, context.expression_types):
            found.append(
                context.diagnostics.at(
                    CODE,
                    site.path,
                    f"{message} (in {site.expr.source!r})",
                    severity=Severity.WARNING,
                    hint=HINT,
                )
            )
    return found


def type_problems(analysis: ExprAnalysis, types: OperandTypes) -> list[str]:
    """What is type-wrong in one compiled expression (also the builder's live check)."""
    return [
        *(p for call in analysis.calls if (p := _call_problem(call, types)) is not None),
        *(p for c in analysis.comparisons if (p := _comparison_problem(c, types)) is not None),
    ]


def _call_problem(call: CallFact, types: OperandTypes) -> str | None:
    if call.function not in COUNT_FUNCTIONS | LIST_FUNCTIONS or not call.args:
        return None
    argument = call.args[0]
    declared = types.of_operand(argument)
    if declared is None or argument.path is None:
        return None
    shape = shape_of(declared)
    if call.function in COUNT_FUNCTIONS and shape not in COUNTED:
        return (
            f"{call.function}() counts the items of a list, a map or text, but "
            f"{path_text(argument.path)} is {describe(declared)}"
        )
    if call.function in LIST_FUNCTIONS and shape is not Shape.LIST:
        shown = path_text(argument.path)
        return f"{call.function}() needs a list, but {shown} is {describe(declared)}"
    return None


def _comparison_problem(comparison: Comparison, types: OperandTypes) -> str | None:
    for path_side, literal in _sides(comparison):
        declared = types.of_operand(path_side)
        if declared is None or path_side.path is None:
            continue
        shown = path_text(path_side.path)
        ordering = comparison.operator in ORDERING
        if ordering and shape_of(declared) in UNORDERED:
            return (
                f"{shown} is {describe(declared)}, which cannot be ordered with "
                f"{comparison.operator}: this fails when it runs"
            )
        if literal_fits(literal.kind, literal.text, declared) is not False:
            continue
        if isinstance(declared, EnumType) and literal.kind is OperandKind.STRING:
            mismatch = f"{shown} is {describe(declared)}; '{literal.text}' is not one of them"
        else:
            mismatch = (
                f"{shown} is {describe(declared)} and the other side is "
                f"{LITERAL_WORDS[literal.kind]}"
            )
        return f"{mismatch}, so {_OUTCOME[comparison.operator]}"
    return None


_OUTCOME = {
    "==": "this comparison is never true",
    "!=": "this comparison is always true",
    **dict.fromkeys(ORDERING, "this comparison fails when it runs"),
}


def _sides(comparison: Comparison) -> Iterator[tuple[Operand, Operand]]:
    """(path operand, literal operand) for each order the comparison has them in."""
    left, right = comparison.left, comparison.right
    if left.kind is OperandKind.PATH and right.kind in LITERAL_WORDS:
        yield left, right
    if right.kind is OperandKind.PATH and left.kind in LITERAL_WORDS:
        yield right, left
