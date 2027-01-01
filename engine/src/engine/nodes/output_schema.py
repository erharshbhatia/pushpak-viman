"""Pydantic models for model output, built from graph types (graph-format §3).

`EXTRACT` asks the model to fill a graph type (`schema: local.X`); model-assisted slot
extraction asks for one slot's type. The model is built from the type definitions, sent as
the response schema, and the validated result is turned back into a plain `Value` for `ctx`.

Mapping: `string`→str, `int`→int, `bool`→bool, `decimal`→number (stored as `Decimal`),
`date`→ISO date (stored as its ISO text; `Value` has no date), `datetime`→datetime with offset,
`duration`→ISO 8601 duration, `enum[...]`→string enum, `list<T>`, `map<string, T>`, and named
types as nested objects. Optional fields are nullable and dropped from the value when absent,
so `has(ctx.x.field)` is false for them.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import GenericAlias
from typing import Any, Literal, cast

from pydantic import AwareDatetime, BaseModel, Field, create_model

from engine.expr.unknown import Value
from engine.graph.types import (
    EnumType,
    ListType,
    MapType,
    NamedType,
    PrimitiveType,
    TypeDef,
    TypeParseError,
    TypeRef,
    parse_type,
)

_PRIMITIVES: dict[str, type] = {
    "string": str,
    "int": int,
    "bool": bool,
    "decimal": float,
    "date": date,
    # Aware only: stored values carry their offset; a naive answer is invalid output.
    "datetime": AwareDatetime,
    "duration": timedelta,
}


@dataclass(frozen=True, slots=True)
class SchemaError:
    """A graph type that cannot be expressed as a model output schema."""

    message: str


class _Unsupported(Exception):
    """Internal: unwinds the recursive build; surfaced as `SchemaError`."""


def build_output_model(
    type_name: str, types: Mapping[str, TypeDef]
) -> type[BaseModel] | SchemaError:
    """The model for named type `type_name` (resolved in `types`, e.g. a graph's
    `local_types`), with nested named types as nested models."""
    try:
        return _Builder(types).named(type_name)
    except _Unsupported as error:
        return SchemaError(str(error))


def build_slot_model(slot_type: str, types: Mapping[str, TypeDef]) -> type[BaseModel] | SchemaError:
    """A `{found, value}` model asking for one value of `slot_type` (a slot's `type` text)."""
    parsed = parse_type(slot_type)
    if isinstance(parsed, TypeParseError):
        return SchemaError(parsed.message)
    try:
        annotation = _Builder(types).annotation(parsed)
    except _Unsupported as error:
        return SchemaError(str(error))
    fields: dict[str, Any] = {
        "found": (bool, Field(description="true only if the message states the value")),
        "value": (annotation | None, Field(default=None, description="the value, if found")),
    }
    return create_model("SlotAnswer", **fields)


def output_value(instance: BaseModel) -> Value:
    """The validated output as a plain `Value` (absent optional fields dropped)."""
    return _plain(instance.model_dump(mode="python", by_alias=True, exclude_none=True))


def _plain(data: object) -> Value:
    match data:
        case bool() | int() | str() | Decimal() | datetime() | timedelta() | None:
            return data
        case float():
            return Decimal(str(data))
        case date():
            return data.isoformat()
        case list():
            return [_plain(item) for item in data]
        case dict():
            return {str(key): _plain(item) for key, item in data.items()}
    raise TypeError(f"unexpected output value {data!r}")


class _Builder:
    def __init__(self, types: Mapping[str, TypeDef]) -> None:
        self._types = types
        self._built: dict[str, type[BaseModel]] = {}
        self._building: set[str] = set()

    def named(self, qualified_name: str) -> type[BaseModel]:
        built = self._built.get(qualified_name)
        if built is not None:
            return built
        type_def = self._types.get(qualified_name)
        if type_def is None:
            raise _Unsupported(f"type {qualified_name} is not a type of this graph")
        if qualified_name in self._building:
            raise _Unsupported(f"type {qualified_name} is recursive")
        self._building.add(qualified_name)
        fields: dict[str, Any] = {}
        for index, field in enumerate(type_def.fields.values()):
            annotation = self.annotation(field.type)
            # Python names are positional so graph field names never clash with BaseModel
            # attributes; the alias is what the model sees and what `ctx` stores.
            if field.required:
                fields[f"f{index}"] = (annotation, Field(alias=field.name))
            else:
                fields[f"f{index}"] = (annotation | None, Field(default=None, alias=field.name))
        model = create_model(qualified_name.rpartition(".")[2], **fields)
        self._building.discard(qualified_name)
        self._built[qualified_name] = model
        return model

    def annotation(self, ref: TypeRef) -> Any:
        match ref:
            case PrimitiveType(name=name):
                return _PRIMITIVES[name]
            case EnumType(values=values):
                # `Literal[...]` of runtime values: a string enum in the JSON Schema.
                return cast(Any, Literal).__getitem__(values)
            case ListType(item=item):
                return GenericAlias(list, (self.annotation(item),))
            case MapType(value=value):
                return GenericAlias(dict, (str, self.annotation(value)))
            case NamedType():
                return self.named(ref.qualified_name)
