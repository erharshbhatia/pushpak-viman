"""Graph type system (graph-format §3): type references, named types, and the registry port.

Named types come from three places: `local.X` (the graph's own `types:`), `engine.X`
(built-ins such as `engine.Counter`), and `<connector>.X` (exported by connector packages
into a `TypeRegistry` at bootstrap).
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

PRIMITIVES = frozenset({"string", "int", "bool", "decimal", "date", "datetime", "duration"})
LOCAL = "local"
ENGINE = "engine"
_NAMED = re.compile(r"^([a-z][a-z0-9_]*)\.([A-Za-z][A-Za-z0-9_]*)$")
_ENUM_VALUE = re.compile(r"^[A-Za-z0-9_]+$")


@dataclass(frozen=True, slots=True)
class PrimitiveType:
    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True, slots=True)
class EnumType:
    values: tuple[str, ...]

    def __str__(self) -> str:
        return f"enum[{', '.join(self.values)}]"


@dataclass(frozen=True, slots=True)
class ListType:
    item: "TypeRef"

    def __str__(self) -> str:
        return f"list<{self.item}>"


@dataclass(frozen=True, slots=True)
class MapType:
    value: "TypeRef"

    def __str__(self) -> str:
        return f"map<string, {self.value}>"


@dataclass(frozen=True, slots=True)
class NamedType:
    namespace: str
    name: str

    @property
    def qualified_name(self) -> str:
        return f"{self.namespace}.{self.name}"

    def __str__(self) -> str:
        return self.qualified_name


type TypeRef = PrimitiveType | EnumType | ListType | MapType | NamedType


@dataclass(frozen=True, slots=True)
class TypeParseError:
    message: str


def parse_type(text: str) -> TypeRef | TypeParseError:
    """Parse `string`, `enum[A, B]`, `list<T>`, `map<string, T>`, or `namespace.Name`."""
    text = text.strip()
    if text in PRIMITIVES:
        return PrimitiveType(text)
    if text.startswith("enum[") and text.endswith("]"):
        values = tuple(v.strip() for v in text[5:-1].split(","))
        if not values or not all(_ENUM_VALUE.match(v) for v in values):
            return TypeParseError(f"invalid enum values in {text!r}")
        if len(set(values)) != len(values):
            return TypeParseError(f"duplicate enum values in {text!r}")
        return EnumType(values)
    if text.startswith("list<") and text.endswith(">"):
        item = parse_type(text[5:-1])
        return item if isinstance(item, TypeParseError) else ListType(item)
    if text.startswith("map<") and text.endswith(">"):
        key, comma, value = text[4:-1].partition(",")
        if not comma or key.strip() != "string":
            return TypeParseError(f"map keys must be string in {text!r}")
        parsed = parse_type(value)
        return parsed if isinstance(parsed, TypeParseError) else MapType(parsed)
    match = _NAMED.match(text)
    if match:
        return NamedType(match.group(1), match.group(2))
    return TypeParseError(f"unknown type {text!r}")


def named_types_in(ref: TypeRef) -> Iterable[NamedType]:
    """Every named type a reference mentions (`list<a.B>` → `a.B`)."""
    match ref:
        case NamedType():
            yield ref
        case ListType(item=item):
            yield from named_types_in(item)
        case MapType(value=value):
            yield from named_types_in(value)
        case _:
            return


@dataclass(frozen=True, slots=True)
class FieldDef:
    """A field of a named type or a tool input. `title`, `description` and `enum_labels` are
    what the builder shows instead of the name and the raw values; they are not part of
    the type, so two definitions that differ only in them are the same type."""

    name: str
    type: TypeRef
    required: bool = True
    title: str | None = field(default=None, compare=False)
    description: str | None = field(default=None, compare=False)
    enum_labels: Mapping[str, str] = field(default_factory=dict, compare=False)
    """A plain label per value of an enum field (or of a list of enum values)."""
    pii: bool = field(default=False, compare=False)
    """The connector marks the field as personal data."""


@dataclass(frozen=True, slots=True)
class TypeDef:
    """A named record type: its qualified name and fields."""

    qualified_name: str
    fields: Mapping[str, FieldDef] = field(default_factory=dict)

    @classmethod
    def of(cls, qualified_name: str, fields: Mapping[str, str]) -> "TypeDef":
        """Build from `{field: "type text"}`; raises `ValueError` on a bad type."""
        defs: dict[str, FieldDef] = {}
        for name, text in fields.items():
            optional = text.endswith("?")
            parsed = parse_type(text.removesuffix("?"))
            if isinstance(parsed, TypeParseError):
                raise ValueError(parsed.message)
            defs[name] = FieldDef(name, parsed, required=not optional)
        return cls(qualified_name, defs)


class TypeRegistry(Protocol):
    """Named types exported by connector packages and the engine (read side)."""

    def resolve(self, qualified_name: str) -> TypeDef | None: ...

    def namespaces(self) -> frozenset[str]: ...


class InMemoryTypeRegistry:
    """The registry connector packages fill at bootstrap and tests fill directly."""

    def __init__(self, types: Iterable[TypeDef] = ()) -> None:
        self._types: dict[str, TypeDef] = {}
        for type_def in (*engine_types(), *types):
            self.register(type_def)

    def register(self, type_def: TypeDef) -> None:
        existing = self._types.get(type_def.qualified_name)
        if existing is not None and existing != type_def:
            raise ValueError(f"type {type_def.qualified_name} is already registered differently")
        self._types[type_def.qualified_name] = type_def

    def resolve(self, qualified_name: str) -> TypeDef | None:
        return self._types.get(qualified_name)

    def namespaces(self) -> frozenset[str]:
        return frozenset(name.partition(".")[0] for name in self._types)

    def definitions(self) -> tuple[TypeDef, ...]:
        """Every registered type, by qualified name (the builder's type catalog)."""
        return tuple(self._types[name] for name in sorted(self._types))


class LayeredTypeRegistry:
    """A graph's `local.*` types over a shared registry (used while validating one graph)."""

    def __init__(self, local: Mapping[str, TypeDef], shared: TypeRegistry) -> None:
        self._local = local
        self._shared = shared

    def resolve(self, qualified_name: str) -> TypeDef | None:
        return self._local.get(qualified_name) or self._shared.resolve(qualified_name)

    def namespaces(self) -> frozenset[str]:
        return self._shared.namespaces() | {LOCAL}


def engine_types() -> tuple[TypeDef, ...]:
    """Built-in named types (graph-format §3)."""
    return (
        TypeDef.of(
            "engine.Counter",
            {
                "count": "int",
                "window_started_at": "datetime?",
                "last_event_at": "datetime?",
                "last_event_ref": "string?",
            },
        ),
    )
