"""`ExpressionEngine` on cel-python (`celpy`), the only module family that imports it.

Compile: parse → refuse trees nested deeper than `MAX_TREE_DEPTH` → analyze (names,
functions, arity) → rewrite namespaced calls and `is_fresh` → build an interpreted program
with the registered functions. Evaluate: convert the activation, run, map CEL errors that mean
"missing" to `UNKNOWN`.

The parser, the analysis and CEL's evaluator all recurse per tree level, so an expression
nested deeply enough (hundreds of parentheses, a guard of a thousand `+` terms) would blow the
Python stack: compile reports it as an `ExprError` ("too deeply nested"), and evaluate raises
`ExpressionEvaluationError` should one ever get that far.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import cast

import celpy
from celpy import celtypes
from celpy.celparser import CELParseError
from celpy.evaluation import CELEvalError

from engine.expr.cel_analysis import FRESH_SLOTS_NAME, analyze, apply_rewrites, tree_depth
from engine.expr.cel_values import (
    COMPARISON_OPERATORS,
    LOGICAL_OPERATORS,
    from_cel,
    heterogeneous,
    is_unknown_error,
    to_cel,
    unknown_error,
)
from engine.expr.functions import IS_FRESH, ExprFunction, FunctionRegistry
from engine.expr.port import (
    UNKNOWN_NAME,
    Activation,
    CompiledExpr,
    ExprError,
    ExpressionEvaluationError,
    ExprScope,
    LiteralValue,
    PathPart,
)
from engine.expr.unknown import Unknown, Value, is_unknown

type CelFunction = Callable[..., object]

MAX_TREE_DEPTH = 300
"""Deepest parse tree compile accepts. A parenthesis costs about ten levels, a binary operator
term one or two; the deepest expression in `graphs/` is 62 levels, and evaluation still has
headroom at 400 levels under a deep call stack."""
TOO_DEEP = "expression too deeply nested"


@dataclass(frozen=True, slots=True)
class _CelCompiledExpr(CompiledExpr):
    runner: celpy.Runner | None = None


class CelExpressionEngine:
    """CEL via cel-python 0.5 with the graph functions from `functions`."""

    def __init__(self, functions: FunctionRegistry) -> None:
        self._functions = functions
        self._environment = celpy.Environment()
        self._program_functions = self._build_program_functions(functions)

    def compile(self, source: str | LiteralValue, scope: ExprScope) -> CompiledExpr | ExprError:
        if not isinstance(source, str):
            return CompiledExpr(source=repr(source), literal=source, is_literal=True)
        try:
            return self._compile(source, scope)
        except RecursionError:
            return ExprError(TOO_DEEP)

    def _compile(self, source: str, scope: ExprScope) -> CompiledExpr | ExprError:
        try:
            tree = self._environment.compile(source)
        except CELParseError as error:
            column = getattr(error, "column", None)
            return ExprError(
                f"syntax error at column {column}" if column else "syntax error", column
            )
        if tree_depth(tree) > MAX_TREE_DEPTH:
            return ExprError(TOO_DEEP)
        result = analyze(tree, scope.names, self._functions)
        if result.errors:
            first = result.errors[0]
            message = "; ".join(e.message for e in result.errors[:3])
            return ExprError(message, first.column)
        program_text = apply_rewrites(source, result.rewrites)
        try:
            program_tree = self._environment.compile(program_text) if result.rewrites else tree
        except CELParseError:
            return ExprError("expression could not be rewritten for evaluation")
        runner = self._environment.program(
            program_tree,
            functions=cast(dict[str, celpy.evaluation.CELFunction], self._program_functions),
        )
        return _CelCompiledExpr(source=source, analysis=result.analysis, runner=runner)

    def evaluate(self, expr: CompiledExpr, activation: Activation) -> Value | Unknown:
        if expr.is_literal:
            return expr.literal
        variables = activation.variables()
        if expr.analysis.simple_path is not None:
            return _lookup(variables, expr.analysis.simple_path)
        if not isinstance(expr, _CelCompiledExpr) or expr.runner is None:
            raise ExpressionEvaluationError(f"expression {expr.source!r} was not compiled by CEL")
        try:
            context = {name: to_cel(value) for name, value in variables.items()}
        except TypeError as error:
            raise ExpressionEvaluationError(str(error)) from error
        context[UNKNOWN_NAME] = unknown_error()
        fresh = [celtypes.StringType(k) for k, v in activation.ctx.items() if not is_unknown(v)]
        context[FRESH_SLOTS_NAME] = celtypes.ListType(fresh)
        try:
            result = expr.runner.evaluate(cast(celpy.evaluation.Context, context))
        except RecursionError as error:
            raise ExpressionEvaluationError(f"{TOO_DEEP} to evaluate") from error
        except CELEvalError as error:
            if is_unknown_error(error):
                reason = error.args[2][0] if len(error.args) > 2 and error.args[2] else ""
                return Unknown(str(reason))
            raise ExpressionEvaluationError(
                f"expression {expr.source!r} failed: {error.args[0] if error.args else error}"
            ) from error
        return from_cel(result)

    @staticmethod
    def _build_program_functions(functions: FunctionRegistry) -> dict[str, CelFunction]:
        program: dict[str, CelFunction] = {}
        for op_name, python_op in COMPARISON_OPERATORS.items():
            original = cast(CelFunction, celpy.evaluation.base_functions[op_name])
            program[op_name] = heterogeneous(original, python_op)
        program.update(LOGICAL_OPERATORS)
        for function in functions:
            program[function.name.replace(".", "__")] = _wrap(function)
        program[IS_FRESH] = _is_fresh
        return program


def _wrap(function: ExprFunction) -> CelFunction:
    def call(*args: object) -> object:
        try:
            result = function.impl(*(from_cel(arg) for arg in args))
        except (KeyError, IndexError, ValueError) as error:
            # Report as a failure of the function, never as a missing field (UNKNOWN).
            raise TypeError(f"{function.name}(): {error}") from error
        return to_cel(result)

    call.__name__ = function.name
    return call


def _is_fresh(slot: object, fresh_slots: object) -> object:
    return celtypes.BoolType(isinstance(fresh_slots, list) and slot in fresh_slots)


def _lookup(
    variables: Mapping[str, Value | Unknown], path: tuple[PathPart, ...]
) -> Value | Unknown:
    """Evaluate a plain path without CEL, so values keep their exact type (e.g. `Decimal`)."""
    current: Value | Unknown = variables.get(str(path[0]), Unknown(f"no {path[0]}"))
    for part in path[1:]:
        if is_unknown(current):
            return current
        if isinstance(part, int) and isinstance(current, list):
            current = current[part] if -len(current) <= part < len(current) else Unknown()
        elif isinstance(part, str) and isinstance(current, dict):
            current = current.get(part, Unknown(f"no field {part!r}"))
        else:
            raise ExpressionEvaluationError(f"cannot select {part!r} from {type(current).__name__}")
    return current
