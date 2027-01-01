"""Type references, registries, and types derived from Pydantic models."""

from datetime import date
from decimal import Decimal
from typing import Literal

import pytest
from pydantic import BaseModel

from engine.graph.model_types import type_defs_from_model
from engine.graph.typecheck import check_path
from engine.graph.types import (
    EnumType,
    InMemoryTypeRegistry,
    ListType,
    MapType,
    NamedType,
    PrimitiveType,
    TypeDef,
    TypeParseError,
    parse_type,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("string", PrimitiveType("string")),
        ("decimal", PrimitiveType("decimal")),
        ("enum[A, B_2]", EnumType(("A", "B_2"))),
        ("list<acme.Account>", ListType(NamedType("acme", "Account"))),
        ("map<string, list<int>>", MapType(ListType(PrimitiveType("int")))),
        ("local.LockDecision", NamedType("local", "LockDecision")),
    ],
)
def test_parse_type(text: str, expected: object) -> None:
    assert parse_type(text) == expected


@pytest.mark.parametrize("text", ["strng", "enum[A, A]", "enum[a b]", "map<int, x.Y>", "list<>"])
def test_parse_type_rejects_bad_types(text: str) -> None:
    assert isinstance(parse_type(text), TypeParseError)


def test_registry_has_engine_types_and_rejects_conflicting_redefinition() -> None:
    registry = InMemoryTypeRegistry()
    counter = registry.resolve("engine.Counter")

    assert counter is not None
    assert set(counter.fields) == {"count", "window_started_at", "last_event_at", "last_event_ref"}
    registry.register(TypeDef.of("acme.X", {"a": "int"}))
    registry.register(TypeDef.of("acme.X", {"a": "int"}))
    with pytest.raises(ValueError, match="already registered"):
        registry.register(TypeDef.of("acme.X", {"a": "string"}))
    assert registry.namespaces() == {"engine", "acme"}


def test_check_path_walks_fields_lists_and_maps() -> None:
    registry = InMemoryTypeRegistry([
        TypeDef.of("acme.Account", {"id": "string", "tags": "map<string, int>"}),
    ])  # fmt: skip
    accounts = ListType(NamedType("acme", "Account"))

    assert check_path(accounts, (0, "id"), registry) is None
    assert check_path(accounts, (0, "tags", "any"), registry) is None
    assert check_path(accounts, ("id",), registry) is not None
    assert (
        check_path(NamedType("acme", "Account"), ("idd",), registry)
        == "acme.Account has no field 'idd'"
    )
    assert check_path(PrimitiveType("string"), ("x",), registry) is not None
    assert check_path(NamedType("acme", "Unknown"), ("x",), registry) is None


class Rebate(BaseModel):
    until: date
    amount: Decimal


class Payable(BaseModel):
    net: Decimal
    status: Literal["OPEN", "PAID"]
    rebate: Rebate | None = None
    history: list[Rebate] = []


def test_type_defs_from_pydantic_models_include_nested_models() -> None:
    defs = {d.qualified_name: d for d in type_defs_from_model("acme", Payable)}

    assert set(defs) == {"acme.Payable", "acme.Rebate"}
    payable = defs["acme.Payable"].fields
    assert payable["net"].type == PrimitiveType("decimal")
    assert payable["status"].type == EnumType(("OPEN", "PAID"))
    assert payable["rebate"].type == NamedType("acme", "Rebate")
    assert payable["rebate"].required is False
    assert payable["history"].type == ListType(NamedType("acme", "Rebate"))
