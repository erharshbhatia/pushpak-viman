"""V026 (warning): a message reads a field its saved value does not have.

A template reading `ctx.order.order_number` where `order` holds a type with no field
`order_number` fails when the message is sent (a missing field is an error, never a blank).
Each `ctx.<slot>.<field>…` path a response or prompt template reads by name is walked
through the slot's declared type while the type is a named record (`local.*`, `engine.*` or a
connector's); lists, maps, primitives and unresolvable types end the check, so this only
reports what the types prove.
"""

from collections.abc import Iterable, Iterator

from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import LintContext
from engine.graph.linter.registry import lint_rule
from engine.graph.positions import YamlPath
from engine.graph.templates import TemplateAnalysis, TemplateError
from engine.graph.types import NamedType, TypeParseError, TypeRef, parse_type

CODE = "V026"
CTX = "ctx"


@lint_rule(CODE, "Messages read fields their saved values have")
def check(context: LintContext) -> list[Diagnostic]:
    found: list[Diagnostic] = []
    for path, analysis in _templates(context):
        for read in sorted(analysis.reads):
            if len(read) < 3 or read[0] != CTX:
                continue
            missing = _missing_field(context, read[1], read[2:])
            if missing is None:
                continue
            field, owner = missing
            dotted = ".".join(read)
            found.append(
                context.diagnostics.at(
                    CODE,
                    path,
                    f"template reads '{dotted}', but {owner} has no field '{field}'",
                    severity=Severity.WARNING,
                    hint=f"use one of the fields of {owner}, or fix the name",
                )
            )
    return found


def _templates(context: LintContext) -> Iterator[tuple[YamlPath, TemplateAnalysis]]:
    graph = context.graph
    for response_id, response in graph.responses.items():
        for key, analysis in response.templates.items():
            yield ("responses", response_id, *key), analysis
    for prompt_id, text in graph.spec.prompts.items():
        analyzed = context.env.templates.analyze(text)
        if not isinstance(analyzed, TemplateError):
            yield ("prompts", prompt_id), analyzed


def _missing_field(
    context: LintContext, slot: str, fields: Iterable[str]
) -> tuple[str, str] | None:
    """The first field the slot's type proves absent, and the type's name; None if every
    field exists or the type cannot tell."""
    declared = context.graph.spec.context.get(slot)
    if declared is None:
        return None  # an undeclared slot is V011's finding
    current: TypeRef | TypeParseError = parse_type(declared.type)
    for field in fields:
        if not isinstance(current, NamedType):
            return None
        definition = context.types.resolve(str(current))
        if definition is None:
            return None
        found = definition.fields.get(field)
        if found is None:
            return field, str(current)
        current = found.type
    return None
