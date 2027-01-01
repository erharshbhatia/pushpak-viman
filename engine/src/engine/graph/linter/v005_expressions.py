"""V005: every expression compiles and type-checks; every declared type resolves.

Type-checking resolves each read path against the declared types (`typecheck.py`):
`ctx.<slot>.<field>…` against the slot's type, `params.<name>` against `params`,
`input.<name>` against `interface.inputs`, and the first field of `turn`, `conversation`,
`traversal`. Undeclared `ctx` slots are V006's to report.
"""

from collections.abc import Iterator

from engine.graph.diagnostics import Diagnostic
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.linter.sites import all_sites
from engine.graph.positions import YamlPath
from engine.graph.typecheck import BUILTIN_FIELDS, check_path, type_problem
from engine.graph.types import TypeRef

CODE = "V005"


@lint_rule(CODE, "Every expression compiles and type-checks; every type resolves")
def check(context: LintContext) -> list[Diagnostic]:
    found = [
        context.diagnostics.at(CODE, issue.path, issue.message)
        for issue in context.graph.issues
        if issue.code == CODE
    ]
    slot_types: dict[str, TypeRef | None] = {}
    for path, text in _declared_types(context):
        resolved, problem = type_problem(text, context.types, connectors=_connectors(context))
        if path[0] == "context":
            slot_types[str(path[1])] = resolved
        if problem is not None:
            found.append(context.diagnostics.at(CODE, path, problem))
    found.extend(_path_problems(context, slot_types))
    return found


def _connectors(context: LintContext) -> frozenset[str]:
    return frozenset(context.graph.spec.graph.connectors)


def _declared_types(context: LintContext) -> Iterator[tuple[YamlPath, str]]:
    spec = context.graph.spec
    for slot, slot_spec in spec.context.items():
        yield ("context", slot, "type"), slot_spec.type
    if spec.interface is not None:
        for section, fields in (
            ("inputs", spec.interface.inputs),
            ("outputs", spec.interface.outputs),
        ):
            for name, field in fields.items():
                yield ("interface", section, name, "type"), field.type
    for type_name, decl in spec.types.items():
        for name, field in decl.fields.items():
            yield ("types", type_name, "fields", name, "type"), field.type
    for policy_id, policy in spec.policies.items():
        for name, field in policy.output.items():
            yield ("policies", policy_id, "output", name, "type"), field.type
    for node_id, node in spec.nodes.items():
        for path, text in node.type_refs():
            yield ("nodes", node_id, *path), text


def _path_problems(context: LintContext, slot_types: dict[str, TypeRef | None]) -> list[Diagnostic]:
    spec = context.graph.spec
    inputs = frozenset(spec.interface.inputs) if spec.interface else frozenset()
    found: list[Diagnostic] = []
    for site in all_sites(context.graph):
        for ref in site.expr.analysis.references:
            problem = _reference_problem(ref.path, context, slot_types, inputs)
            if problem is not None:
                found.append(
                    context.diagnostics.at(CODE, site.path, f"{problem} (in {site.expr.source!r})")
                )
    return found


def _reference_problem(
    path: tuple[str | int, ...],
    context: LintContext,
    slot_types: dict[str, TypeRef | None],
    inputs: frozenset[str],
) -> str | None:
    root, rest = str(path[0]), path[1:]
    if not rest:
        return None
    head = rest[0]
    if root == "params" and head not in context.graph.spec.params:
        return f"unknown parameter 'params.{head}'"
    if root == "input" and head not in inputs:
        return f"unknown input 'input.{head}' (not in interface.inputs)"
    if root in BUILTIN_FIELDS and head not in BUILTIN_FIELDS[root]:
        return f"'{root}' has no field '{head}'"
    if root == "ctx":
        slot_type = slot_types.get(str(head))
        if slot_type is not None:
            problem = check_path(slot_type, rest[1:], context.types)
            return f"ctx.{head}: {problem}" if problem else None
    return None
