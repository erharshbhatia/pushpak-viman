"""Derive graph `TypeDef`s from Pydantic models, so connectors export types without retyping.

`type_defs_from_model("acme", Account)` returns `acme.Account` plus a `TypeDef` for every
nested model it references (each named `<namespace>.<ClassName>`).

A field's `Field(title=..., description=...)` become its builder label and help, and an enum
class carrying value labels (`ENUM_LABELS_ATTRIBUTE`, set by the connector SDK's
`value_labels`) gives every field of that enum its value labels.
"""

import types
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import Enum
from typing import Annotated, Any, Literal, TypeAliasType, Union, get_args, get_origin

from pydantic import BaseModel

from engine.graph.pii import is_marked, personal_data
from engine.graph.types import (
    EnumType,
    FieldDef,
    ListType,
    MapType,
    NamedType,
    PrimitiveType,
    TypeDef,
    TypeRef,
)

ENUM_LABELS_ATTRIBUTE = "__value_labels__"
"""Attribute of an enum class holding `{value: label}` (see `engine.tools.sdk.value_labels`)."""
VALUE_LABELS_KEY = "value_labels"
"""`Field(json_schema_extra={"value_labels": {...}})`: value labels of a `Literal` field."""

_PRIMITIVES: dict[type, str] = {
    bool: "bool",
    int: "int",
    str: "string",
    float: "decimal",
    Decimal: "decimal",
    datetime: "datetime",
    date: "date",
    timedelta: "duration",
}


def type_defs_from_model(namespace: str, model: type[BaseModel]) -> list[TypeDef]:
    found: dict[str, TypeDef] = {}
    _collect(namespace, model, found)
    return list(found.values())


def _collect(namespace: str, model: type[BaseModel], found: dict[str, TypeDef]) -> None:
    qualified = f"{namespace}.{model.__name__}"
    if qualified in found:
        return
    found[qualified] = TypeDef(qualified)  # placeholder breaks recursion
    fields: dict[str, FieldDef] = {}
    for name, info in model.model_fields.items():
        annotation, optional = _strip_optional(info.annotation)
        ref = _type_ref(namespace, annotation, found)
        fields[info.alias or name] = FieldDef(
            info.alias or name,
            ref,
            required=info.is_required() and not optional,
            title=info.title,
            description=info.description,
            enum_labels=_field_labels(info.json_schema_extra) or enum_labels_of(annotation),
            pii=is_marked(info.json_schema_extra) or personal_data(info.annotation).whole,
        )
    found[qualified] = TypeDef(qualified, fields)


def enum_labels_of(annotation: object) -> Mapping[str, str]:
    """The value labels of an enum annotation (or of the items of a list of enums); empty when
    the enum declares none."""
    annotation = _plain(annotation)
    origin = get_origin(annotation)
    if origin in (list, tuple, set, frozenset):
        return enum_labels_of(get_args(annotation)[0])
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        labels = getattr(annotation, ENUM_LABELS_ATTRIBUTE, None)
        if isinstance(labels, Mapping):
            return {str(value): str(label) for value, label in labels.items()}
    return {}


def _field_labels(extra: object) -> Mapping[str, str]:
    labels = extra.get(VALUE_LABELS_KEY) if isinstance(extra, Mapping) else None
    if not isinstance(labels, Mapping):
        return {}
    return {str(value): str(label) for value, label in labels.items()}


def _plain(annotation: Any) -> Any:
    """The type itself, without `Annotated` metadata and type aliases around it."""
    while True:
        if isinstance(annotation, TypeAliasType):
            annotation = annotation.__value__
        elif get_origin(annotation) is Annotated:
            annotation = annotation.__origin__
        else:
            return annotation


def _strip_optional(annotation: object) -> tuple[object, bool]:
    annotation = _plain(annotation)
    if get_origin(annotation) in (Union, types.UnionType):
        members = [a for a in get_args(annotation) if a is not type(None)]
        if len(members) == 1:
            return _plain(members[0]), len(members) != len(get_args(annotation))
    return annotation, False


def _type_ref(namespace: str, annotation: object, found: dict[str, TypeDef]) -> TypeRef:
    annotation = _plain(annotation)
    origin = get_origin(annotation)
    if origin is Literal:
        return EnumType(tuple(str(value) for value in get_args(annotation)))
    if origin in (list, tuple, set, frozenset):
        return ListType(_type_ref(namespace, get_args(annotation)[0], found))
    if origin is dict:
        return MapType(_type_ref(namespace, get_args(annotation)[1], found))
    if isinstance(annotation, type):
        if issubclass(annotation, BaseModel):
            _collect(namespace, annotation, found)
            return NamedType(namespace, annotation.__name__)
        if issubclass(annotation, Enum):
            return EnumType(tuple(str(member.value) for member in annotation))
        for python_type, name in _PRIMITIVES.items():
            if issubclass(annotation, python_type):
                return PrimitiveType(name)
    raise TypeError(f"cannot express {annotation!r} as a graph type")
