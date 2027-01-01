"""Whether a value fits a declared type, from types alone (validation V019-V023).

cel-python has no static type checker, so these checks only compare what is known
without evaluating: a declared type with another declared type (a slot passed to a subgraph
input) or with a literal (`'PAYED'` against `enum[PENDING, PAID]`). Each answer is True,
False, or None ("cannot be told"); the rules warn only on False, so a doubtful case never
produces a finding.
"""

from collections.abc import Mapping
from enum import StrEnum

from engine.expr.port import OperandKind
from engine.graph.types import EnumType, ListType, MapType, NamedType, PrimitiveType, TypeRef


class Shape(StrEnum):
    """How a value of a declared type looks at runtime."""

    TEXT = "text"
    TIME = "time"
    """`date`, `datetime`, `duration`: text (or a duration) at runtime."""
    NUMBER = "number"
    BOOL = "bool"
    ENUM = "enum"
    LIST = "list"
    MAP = "map"
    RECORD = "record"


_PRIMITIVE_SHAPES: Mapping[str, Shape] = {
    "string": Shape.TEXT,
    "date": Shape.TIME,
    "datetime": Shape.TIME,
    "duration": Shape.TIME,
    "int": Shape.NUMBER,
    "decimal": Shape.NUMBER,
    "bool": Shape.BOOL,
}
_LITERAL_SHAPES: Mapping[OperandKind, frozenset[Shape]] = {
    OperandKind.STRING: frozenset({Shape.TEXT, Shape.TIME, Shape.ENUM}),
    OperandKind.NUMBER: frozenset({Shape.NUMBER}),
    OperandKind.BOOL: frozenset({Shape.BOOL}),
    OperandKind.LIST: frozenset({Shape.LIST}),
    OperandKind.MAP: frozenset({Shape.MAP, Shape.RECORD}),
}
LITERAL_WORDS: Mapping[OperandKind, str] = {
    OperandKind.STRING: "text",
    OperandKind.NUMBER: "a number",
    OperandKind.BOOL: "true/false",
    OperandKind.LIST: "a list",
    OperandKind.MAP: "a map",
}
DURATION = PrimitiveType("duration")
DECIMAL = PrimitiveType("decimal")


def shape_of(ref: TypeRef) -> Shape:
    match ref:
        case PrimitiveType(name=name):
            return _PRIMITIVE_SHAPES.get(name, Shape.TEXT)
        case EnumType():
            return Shape.ENUM
        case ListType():
            return Shape.LIST
        case MapType():
            return Shape.MAP
        case NamedType():
            return Shape.RECORD


def describe(ref: TypeRef) -> str:
    """A declared type in words: `one of A, B`, `a list of acme.Order`, `one acme.Customer`."""
    match ref:
        case EnumType(values=values):
            return f"one of {', '.join(values)}"
        case ListType(item=item):
            return f"a list of {item}"
        case MapType():
            return "a map"
        case PrimitiveType(name="string"):
            return "text"
        case PrimitiveType(name="bool"):
            return "true/false (bool)"
        case PrimitiveType(name="int"):
            return "an int"
        case PrimitiveType(name=name):
            return f"a {name}"
        case NamedType():
            return f"one {ref}"


def literal_fits(kind: OperandKind, text: str | None, expected: TypeRef) -> bool | None:
    """Whether a literal of `kind` (a string literal's value `text`) can be a value of
    `expected`. None for `null` and for anything that is not a literal."""
    shapes = _LITERAL_SHAPES.get(kind)
    if shapes is None:
        return None
    if kind is OperandKind.NUMBER and expected == DURATION:
        return True  # a number of seconds
    if kind is OperandKind.STRING and isinstance(expected, EnumType):
        return None if text is None else text in expected.values
    return shape_of(expected) in shapes


def type_fits(actual: TypeRef, expected: TypeRef) -> bool | None:
    """Whether a value declared as `actual` can be used where `expected` is declared. Only
    clear mismatches are False: two different record types, or text into an enum, are None."""
    if actual == expected:
        return True
    have, want = shape_of(actual), shape_of(expected)
    match want:
        case Shape.RECORD | Shape.MAP:
            return None if have in (Shape.RECORD, Shape.MAP) else False
        case Shape.LIST:
            if isinstance(actual, ListType) and isinstance(expected, ListType):
                return type_fits(actual.item, expected.item)
            return False
        case Shape.ENUM:
            if isinstance(actual, EnumType) and isinstance(expected, EnumType):
                return set(actual.values) <= set(expected.values)
            return None if have in (Shape.TEXT, Shape.TIME) else False
        case Shape.TEXT:
            return have in (Shape.TEXT, Shape.TIME, Shape.ENUM)
        case Shape.TIME:
            if have is Shape.NUMBER:
                return expected == DURATION
            return None if have in (Shape.TEXT, Shape.TIME) else False
        case Shape.NUMBER:
            if have is not Shape.NUMBER:
                return False
            # An int fits a decimal; a decimal into an int may or may not be whole.
            return True if expected == DECIMAL else None
        case Shape.BOOL:
            return False
