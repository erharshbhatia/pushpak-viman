"""The declared type of an operand in one graph (V019-V023): what V005's path resolution knows.

A read path has a type when its root is declared: `ctx.<slot>` (the slot's `type`),
`input.<name>` (`interface.inputs`), `params.<name>` (the kind of the parameter's value);
fields and list items follow the local and connector types. Anything else (an operator or
function result, a macro variable, `turn.*`) has no known type, and the rules say nothing
about it.
"""

from collections.abc import Mapping
from typing import Protocol

from engine.domain.values import JsonValue
from engine.expr.port import CompiledExpr, Operand, OperandKind, PathPart
from engine.graph.spec.graph import GraphSpec, ParamValue
from engine.graph.typecheck import resolve_path
from engine.graph.types import PrimitiveType, TypeParseError, TypeRef, TypeRegistry, parse_type


class OperandTypes(Protocol):
    """The declared type of an operand, where one is known (V023 and the live check)."""

    def of_operand(self, operand: Operand) -> TypeRef | None: ...


class ExpressionTypes:
    """`OperandTypes` over declared roots: `ctx` slots, `input` fields, `params` values."""

    def __init__(self, roots: Mapping[str, Mapping[str, TypeRef]], types: TypeRegistry) -> None:
        self._roots = roots
        self._types = types

    @classmethod
    def of_spec(cls, spec: GraphSpec, types: TypeRegistry) -> "ExpressionTypes":
        inputs = spec.interface.inputs if spec.interface is not None else {}
        return cls(
            {
                "ctx": parsed_types({name: slot.type for name, slot in spec.context.items()}),
                "input": parsed_types({name: field.type for name, field in inputs.items()}),
                "params": {name: param_type(value) for name, value in spec.params.items()},
            },
            types,
        )

    @classmethod
    def of_document(
        cls, document: Mapping[str, JsonValue], types: TypeRegistry
    ) -> "ExpressionTypes":
        """The same roots read leniently from a raw, possibly half-written document (the
        builder's live check): sections and entries that do not read cleanly are left out."""
        inputs = _section(_section(document, "interface"), "inputs")
        return cls(
            {
                "ctx": _raw_types(_section(document, "context")),
                "input": _raw_types(inputs),
                "params": {
                    name: param_type(value)
                    for name, value in _section(document, "params").items()
                    if isinstance(value, str | bool | int | float)
                },
            },
            types,
        )

    def of_path(self, path: tuple[PathPart, ...]) -> TypeRef | None:
        """The declared type at `path` (`("ctx", "account", "id")`), or None if unknown."""
        if len(path) < 2:
            return None
        base = self._roots.get(str(path[0]), {}).get(str(path[1]))
        return None if base is None else resolve_path(base, path[2:], self._types)

    def of_operand(self, operand: Operand) -> TypeRef | None:
        if operand.kind is not OperandKind.PATH or operand.path is None:
            return None
        return self.of_path(operand.path)

    def parse(self, text: str) -> TypeRef | None:
        """A declared type text, or None when it does not parse (V005 reports it)."""
        parsed = parse_type(text)
        return None if isinstance(parsed, TypeParseError) else parsed


def whole_operand(expr: CompiledExpr) -> Operand:
    """The whole expression as an operand; YAML literals (numbers, booleans) included."""
    if expr.is_literal:
        kind = OperandKind.BOOL if isinstance(expr.literal, bool) else OperandKind.NUMBER
        return Operand(kind)
    return expr.analysis.whole or Operand(OperandKind.OTHER)


def source_text(expr: CompiledExpr) -> str:
    """The expression as the author wrote it (YAML booleans as `true`/`false`)."""
    if expr.is_literal and isinstance(expr.literal, bool):
        return "true" if expr.literal else "false"
    return expr.source


def path_text(path: tuple[PathPart, ...]) -> str:
    """`("ctx", "items", 0, "id")` → `ctx.items[0].id`."""
    text = str(path[0])
    for part in path[1:]:
        text += f"[{part}]" if isinstance(part, int) else f".{part}"
    return text


def _section(document: Mapping[str, JsonValue], key: str) -> Mapping[str, JsonValue]:
    value = document.get(key)
    return value if isinstance(value, dict) else {}


def _raw_types(entries: Mapping[str, JsonValue]) -> dict[str, TypeRef]:
    """`{name: {type: "..."}}` entries whose type is text, parsed (`parsed_types`)."""
    texts: dict[str, str] = {}
    for name, entry in entries.items():
        text = entry.get("type") if isinstance(entry, dict) else None
        if isinstance(text, str):
            texts[name] = text
    return parsed_types(texts)


def parsed_types(texts: Mapping[str, str]) -> dict[str, TypeRef]:
    """Each name with its parsed type; names whose type does not parse are left out."""
    found: dict[str, TypeRef] = {}
    for name, text in texts.items():
        parsed = parse_type(text)
        if not isinstance(parsed, TypeParseError):
            found[name] = parsed
    return found


def param_type(value: ParamValue) -> TypeRef:
    """The type of a parameter, from its value."""
    if isinstance(value, bool):
        return PrimitiveType("bool")
    if isinstance(value, int):
        return PrimitiveType("int")
    if isinstance(value, float):
        return PrimitiveType("decimal")
    return PrimitiveType("string")
