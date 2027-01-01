"""Extract sound constraints from the small CEL subset used by fixture synthesis."""

import json
import re
from collections.abc import Collection, Mapping
from dataclasses import replace

from engine.domain.coverage import Constraint, ConstraintValue
from engine.graph.analysis.dataflow import RouteEdge, tool_writer
from engine.graph.compiled import CompiledGraph, CompiledNode
from engine.graph.spec.nodes.branch import BranchSpec

_PATH = r"ctx\.[a-zA-Z_][\w]*(?:\.[a-zA-Z_][\w]*|\[\d+\])*"
_PARAM = r"params\.[a-zA-Z_]\w*"
_PRESENT = re.compile(r"has\((?P<path>(?:ctx|input)\.[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*)\)")
_LITERAL = r"""(?:true|false|null|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|"(?:[^"\\]|\\.)*"|'[^'\\]*')"""
_COMPARE = re.compile(
    rf"(?:(?P<size>(?:size|count)\((?P<collection>{_PATH})\))|(?P<path>{_PATH}))"
    rf"\s*(?P<op>==|!=|<=|>=|<|>)\s*(?P<value>{_LITERAL}|{_PATH}|{_PARAM})"
)
_NEGATE = {"==": "!=", "!=": "==", "<": ">=", "<=": ">", ">": "<=", ">=": "<"}


def guard_constraint(
    expression: str, *, truth: bool = True, params: Mapping[str, object] | None = None
) -> Constraint:
    """Do not guess for disjunctions or unknown macro calls."""
    source = expression.strip()
    if re.fullmatch(_PATH, source):
        return Constraint(source, "==", truth)
    if source.startswith("!") and re.fullmatch(_PATH, source[1:].strip()):
        return Constraint(source[1:].strip(), "==", not truth)
    if presence := _PRESENT.fullmatch(source):
        return Constraint(presence["path"], "present", truth)
    match = _COMPARE.fullmatch(source)
    if match is None:
        return Constraint(expression, "OPAQUE")
    literal = match["value"]
    value: ConstraintValue
    if re.fullmatch(_PATH, literal):
        value = {"ctx": literal}
    elif re.fullmatch(_PARAM, literal):
        resolved = params.get(literal.removeprefix("params.")) if params else None
        if not isinstance(resolved, (bool, int, float, str)):
            return Constraint(expression, "OPAQUE")
        value = resolved
    else:
        try:
            value = literal[1:-1] if literal.startswith("'") else json.loads(literal)
        except ValueError:
            return Constraint(expression, "OPAQUE")
    operator = match["op"] if truth else _NEGATE[match["op"]]
    if match["size"]:
        operator = f"size{operator}"
    return Constraint(match["collection"] or match["path"], operator, value)


def edge_constraints(
    graph: CompiledGraph,
    node: CompiledNode,
    label: str,
    branch: int,
    history: tuple[RouteEdge, ...],
) -> tuple[Constraint, ...]:
    raw = node.spec.edges.get(label)
    guards: list[Constraint] = []
    if isinstance(raw, list):
        guards.extend(
            constraint
            for index, target in enumerate(raw[: branch + 1])
            if target.when is not None
            for constraint in _guard_constraints(
                target.when, truth=index == branch, params=graph.spec.params
            )
        )
    if isinstance(node.spec, BranchSpec) and node.spec.switch is not None:
        guards.extend(_switch_constraints(str(node.spec.switch), label, node.edges))
    resolved = []
    for constraint in guards:
        if constraint.operator == "OPAQUE":
            resolved.append(constraint)
            continue
        writer = tool_writer(graph, history, constraint.path)
        resolved.append(
            replace(constraint, writer_node=writer.node, tool=writer.tool, field=writer.field)
            if writer
            else constraint
        )
    return tuple(resolved)


def _guard_constraints(
    expression: str, *, truth: bool, params: Mapping[str, object]
) -> tuple[Constraint, ...]:
    # Split only if every part independently parses; never split strings or mixed logic.
    if truth and "&&" in expression:
        constraints = tuple(
            guard_constraint(part, params=params) for part in expression.split("&&")
        )
        if all(c.operator != "OPAQUE" for c in constraints):
            return constraints
    return (guard_constraint(expression, truth=truth, params=params),)


def _switch_constraints(
    expression: str, label: str, labels: Collection[str]
) -> tuple[Constraint, ...]:
    if label == "unknown" or not re.fullmatch(_PATH, expression):
        return (Constraint(expression, "OPAQUE"),)
    if label != "default":
        return (Constraint(expression, "==", _switch_value(label)),)
    return tuple(
        Constraint(expression, "!=", _switch_value(candidate))
        for candidate in labels
        if candidate not in {"default", "unknown"}
    )


def _switch_value(label: str) -> str | bool:
    if label == "true":
        return True
    if label == "false":
        return False
    return label
