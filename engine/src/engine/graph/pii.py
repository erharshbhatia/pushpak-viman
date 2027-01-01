"""Which fields of a connector's models hold personal data (`Field(json_schema_extra=PII)`).

A mark counts wherever Pydantic lets an author put it: on the field, inside `Annotated`, behind
a type alias, on the items of a list or map, or in a callable `json_schema_extra`. A mark that
cannot be read counts as personal, so a mistake hides a value instead of showing it.
"""

import dataclasses
import types
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Literal, NewType, TypeAliasType, get_args, get_origin, is_typeddict
from typing import get_type_hints as hints_of

from pydantic import AliasChoices, AliasPath, BaseModel
from pydantic.fields import ComputedFieldInfo, FieldInfo

PII_KEY = "pii"


@dataclass(frozen=True, slots=True)
class PersonalData:
    """What is personal inside a type: `fields` by name and alias; `whole` when the value
    itself is, so it has no field name to go by."""

    fields: frozenset[str] = frozenset()
    whole: bool = False


def personal_data(annotation: Any) -> PersonalData:
    found: set[str] = set()
    whole = _scan(annotation, found, frozenset())
    return PersonalData(frozenset(found), whole)


def is_marked(extra: object) -> bool:
    """Whether a `json_schema_extra` carries the mark. A callable is asked what it adds."""
    if extra is None:
        return False
    if isinstance(extra, Mapping):
        return bool(extra.get(PII_KEY))
    if not callable(extra):
        return True
    return _callable_marks(extra)


def _callable_marks(extra: Callable[..., object]) -> bool:
    schema: dict[str, Any] = {}
    try:
        extra(schema)
    except Exception:
        return True
    return bool(schema.get(PII_KEY))


def _scan(annotation: Any, found: set[str], seen: frozenset[type]) -> bool:
    """Collect the personal field names inside `annotation`; true when the value itself is
    personal."""
    if isinstance(annotation, TypeAliasType):
        return _scan(annotation.__value__, found, seen)
    if isinstance(annotation, NewType):
        return _scan(annotation.__supertype__, found, seen)
    metadata = getattr(annotation, "__metadata__", None)
    if metadata is not None:  # Annotated[...]
        inside = _scan(annotation.__origin__, found, seen)
        return inside or any(isinstance(m, FieldInfo) and _is_personal(m) for m in metadata)
    origin = get_origin(annotation)
    if origin is Literal:
        return False
    if origin is not None:
        parts = [*get_args(annotation)]
        if isinstance(origin, TypeAliasType | type) and origin is not types.UnionType:
            parts.append(origin)  # a generic alias or model has fields of its own
        whole_parts = [_scan(part, found, seen) for part in parts]  # collect from every part
        return any(whole_parts)
    if not isinstance(annotation, type) or annotation in seen:
        return False
    whole = False
    for names, inner, marked in _fields(annotation):
        personal = _scan(inner, found, seen | {annotation}) or marked
        if personal and names:
            found.update(names)
        whole = whole or (personal and not names)
    return whole


def _is_personal(info: FieldInfo | ComputedFieldInfo) -> bool:
    return is_marked(info.json_schema_extra)


def _fields(model: type) -> Iterator[tuple[frozenset[str], Any, bool]]:
    """Each field's names in JSON (none for a root model's value), its type, and its mark."""
    if issubclass(model, BaseModel):
        for name, info in model.model_fields.items():
            names = frozenset() if model.__pydantic_root_model__ else _names(name, info)
            yield names, info.annotation, _is_personal(info)
        for name, computed in model.model_computed_fields.items():
            yield _names(name, computed), computed.return_type, _is_personal(computed)
        return
    declared = getattr(model, "__pydantic_fields__", None)
    if isinstance(declared, Mapping):  # a Pydantic dataclass
        for name, info in declared.items():
            yield _names(name, info), info.annotation, _is_personal(info)
    elif is_typeddict(model) or dataclasses.is_dataclass(model):
        for name, hint in hints_of(model, include_extras=True).items():
            yield frozenset({name}), hint, False


def _names(name: str, info: FieldInfo | ComputedFieldInfo) -> frozenset[str]:
    """The names the field may have in JSON: its own and every alias."""
    names = {name}
    for alias in (
        info.alias,
        getattr(info, "validation_alias", None),
        getattr(info, "serialization_alias", None),
    ):
        choices = alias.choices if isinstance(alias, AliasChoices) else [alias]
        for choice in choices:
            first = choice.path[0] if isinstance(choice, AliasPath) else choice
            if isinstance(first, str):
                names.add(first)
    return frozenset(names)
