"""As-you-type checks of one expression or one template (the builder's `/validate/expression`,
`/validate/template`).

They apply the rules the full validator applies to that one field (V005 compile and
type-check, V006 declared slots, V011 template variables and filters, and V023 type-wrong calls
and comparisons as warnings) against the graph document being edited. The document is read
leniently: while a graph is half written most of it may be invalid, so each section that
reads cleanly (context slots, params, interface inputs, local types) is used and the rest is
ignored.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from engine.domain.values import JsonValue
from engine.expr.port import ROOT_NAMES, CompiledExpr, ExprError, ExprScope
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import ValidationEnv
from engine.graph.linter.expression_types import ExpressionTypes
from engine.graph.linter.v011_responses import JINJA_GLOBALS
from engine.graph.linter.v023_expression_types import CODE as EXPRESSION_TYPES
from engine.graph.linter.v023_expression_types import HINT as TYPE_HINT
from engine.graph.linter.v023_expression_types import type_problems
from engine.graph.spec.common import CelSource
from engine.graph.templates import TEMPLATE_ROOTS, TemplateError
from engine.graph.typecheck import BUILTIN_FIELDS, check_path
from engine.graph.types import (
    LOCAL,
    FieldDef,
    LayeredTypeRegistry,
    TypeDef,
    TypeParseError,
    TypeRef,
    parse_type,
)

EXPRESSIONS = "V005"
CONTEXT = "V006"
TEMPLATES = "V011"
FIELD = "<field>"


@dataclass(frozen=True, slots=True, kw_only=True)
class DocumentFacts:
    """What one field may refer to, read from a possibly invalid graph document."""

    is_subgraph: bool = False
    slots: Mapping[str, TypeRef | None] | None = None
    """Declared `ctx` slots and their types (None: no document, so slots are not checked)."""
    params: frozenset[str] | None = None
    inputs: frozenset[str] | None = None
    local_types: Mapping[str, TypeDef] | None = None

    @classmethod
    def of(cls, document: Mapping[str, JsonValue] | None) -> "DocumentFacts":
        if document is None:
            return cls()
        header = _mapping(document.get("graph"))
        interface = _mapping(document.get("interface"))
        return cls(
            is_subgraph=header.get("kind") == "SUBGRAPH",
            slots={
                name: _type(_mapping(slot).get("type"))
                for name, slot in _mapping(document.get("context")).items()
            },
            params=frozenset(_mapping(document.get("params"))),
            inputs=frozenset(_mapping(interface.get("inputs"))),
            local_types=_local_types(_mapping(document.get("types"))),
        )


def check_expression(
    source: CelSource,
    env: ValidationEnv,
    *,
    document: Mapping[str, JsonValue] | None = None,
    local_names: frozenset[str] = frozenset(),
    yaml_path: str = FIELD,
) -> tuple[Diagnostic, ...]:
    """Compile `source` in the scope of `document` (plus node-local names such as `value`,
    `item`, `result`) and resolve every path it reads."""
    facts = DocumentFacts.of(document)
    names = ROOT_NAMES if facts.is_subgraph or document is None else ROOT_NAMES - {"input"}
    compiled = env.expressions.compile(source, ExprScope(names | local_names))
    if isinstance(compiled, ExprError):
        return (_error(EXPRESSIONS, compiled.message, yaml_path, column=compiled.column),)
    errors = [
        _error(code, message, yaml_path, column=column)
        for code, message, column in _reference_problems(compiled, facts, env)
    ]
    return (*errors, *_type_warnings(compiled, document, facts, env, yaml_path))


def check_template(
    text: str,
    env: ValidationEnv,
    *,
    document: Mapping[str, JsonValue] | None = None,
    local_names: frozenset[str] = frozenset(),
    yaml_path: str = FIELD,
) -> tuple[Diagnostic, ...]:
    """Parse `text` as a response template and check its variables and filters."""
    analysis = env.templates.analyze(text)
    if isinstance(analysis, TemplateError):
        return (_error(TEMPLATES, analysis.message, yaml_path, line=analysis.line),)
    facts = DocumentFacts.of(document)
    found: list[Diagnostic] = []
    for name in sorted(analysis.root_names - TEMPLATE_ROOTS - JINJA_GLOBALS - local_names):
        found.append(_error(TEMPLATES, f"template reads unknown variable '{name}'", yaml_path))
    if facts.slots is not None:
        for slot in sorted(analysis.ctx_slots - set(facts.slots)):
            found.append(_error(TEMPLATES, f"template reads undeclared ctx.{slot}", yaml_path))
    for name in sorted(analysis.filters - env.template_filters):
        found.append(_error(TEMPLATES, f"template uses unknown filter '{name}'", yaml_path))
    return tuple(found)


def _reference_problems(
    compiled: CompiledExpr, facts: DocumentFacts, env: ValidationEnv
) -> list[tuple[str, str, int | None]]:
    types = LayeredTypeRegistry(facts.local_types or {}, env.types)
    problems: list[tuple[str, str, int | None]] = []
    for reference in compiled.analysis.references:
        root, rest = reference.root, reference.path[1:]
        if not rest:
            continue
        head = str(rest[0])
        problem: tuple[str, str] | None = None
        if root == "ctx" and facts.slots is not None:
            if head not in facts.slots:
                problem = (CONTEXT, f"reads undeclared ctx.{head}")
            else:
                slot_type = facts.slots[head]
                found = check_path(slot_type, rest[1:], types) if slot_type else None
                problem = (EXPRESSIONS, f"ctx.{head}: {found}") if found else None
        elif root == "params" and facts.params is not None and head not in facts.params:
            problem = (EXPRESSIONS, f"unknown parameter 'params.{head}'")
        elif root == "input" and facts.inputs is not None and head not in facts.inputs:
            problem = (EXPRESSIONS, f"unknown input 'input.{head}' (not in interface.inputs)")
        elif root in BUILTIN_FIELDS and head not in BUILTIN_FIELDS[root]:
            problem = (EXPRESSIONS, f"'{root}' has no field '{head}'")
        if problem is not None:
            problems.append((*problem, reference.column))
    return problems


def _type_warnings(
    compiled: CompiledExpr,
    document: Mapping[str, JsonValue] | None,
    facts: DocumentFacts,
    env: ValidationEnv,
    yaml_path: str,
) -> list[Diagnostic]:
    """V023 for this one expression: a valid tick should not hide a comparison
    that is never true."""
    if document is None:
        return []
    types = ExpressionTypes.of_document(
        document, LayeredTypeRegistry(facts.local_types or {}, env.types)
    )
    return [
        Diagnostic(
            code=EXPRESSION_TYPES,
            severity=Severity.WARNING,
            message=message,
            yaml_path=yaml_path,
            hint=TYPE_HINT,
        )
        for message in type_problems(compiled.analysis, types)
    ]


def _local_types(section: Mapping[str, JsonValue]) -> dict[str, TypeDef]:
    types: dict[str, TypeDef] = {}
    for name, declaration in section.items():
        fields: dict[str, FieldDef] = {}
        for field_name, raw in _mapping(_mapping(declaration).get("fields")).items():
            field = _mapping(raw)
            parsed = _type(field.get("type"))
            if parsed is not None:
                fields[field_name] = FieldDef(
                    field_name, parsed, field.get("required") is not False
                )
        types[f"{LOCAL}.{name}"] = TypeDef(f"{LOCAL}.{name}", fields)
    return types


def _type(text: JsonValue) -> TypeRef | None:
    if not isinstance(text, str):
        return None
    parsed = parse_type(text)
    return None if isinstance(parsed, TypeParseError) else parsed


def _mapping(value: JsonValue | None) -> Mapping[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def _error(
    code: str,
    message: str,
    yaml_path: str,
    *,
    line: int | None = None,
    column: int | None = None,
) -> Diagnostic:
    return Diagnostic(
        code=code,
        severity=Severity.ERROR,
        message=message,
        yaml_path=yaml_path,
        line=line,
        column=column,
    )
