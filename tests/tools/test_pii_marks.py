"""Every place a connector author can put the PII mark is found, and doubt counts as personal."""

from dataclasses import dataclass
from typing import Annotated, Any, TypedDict

import pytest
from pydantic import BaseModel, Field, RootModel, computed_field

from engine.graph.model_types import type_defs_from_model
from engine.tools.redaction import REDACTED, PiiRedactor, pii_fields
from engine.tools.sdk import PII


class Person(BaseModel):
    name: str = Field(json_schema_extra=PII)
    city: str


type People = list[Person]
type Phone = Annotated[str, Field(json_schema_extra=PII)]


class Phones(RootModel[list[Phone]]):
    pass


class Post(TypedDict):
    phone: Phone
    title: str


@dataclass
class Card:
    phone: Phone
    title: str


def _adds_the_mark(schema: dict[str, Any]) -> None:
    schema["pii"] = True


def _adds_a_label(schema: dict[str, Any]) -> None:
    schema["label"] = "Plain"


def _breaks(schema: dict[str, Any]) -> None:
    raise KeyError("title")


class Marks(BaseModel):
    called: str = Field(json_schema_extra=_adds_the_mark)
    labelled: str = Field(json_schema_extra=_adds_a_label)
    unreadable: str = Field(json_schema_extra=_breaks)
    items: list[Phone]
    by_key: dict[str, Phone]
    renamed: str = Field(serialization_alias="shownAs", json_schema_extra=PII)
    plain: str

    @computed_field(json_schema_extra=PII)  # type: ignore[prop-decorator]
    @property
    def derived(self) -> str:
        return self.called


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (list[Annotated[Person, "note"]], {"name"}),
        (People, {"name"}),
        (dict[str, People] | None, {"name"}),
        (Post, {"phone"}),
        (list[Card], {"phone"}),
        (
            Marks,
            {"called", "unreadable", "items", "by_key", "renamed", "shownAs", "derived"},
        ),
    ],
)
def test_marks_are_found_wherever_they_are(annotation: Any, expected: set[str]) -> None:
    assert pii_fields(annotation) == expected


@pytest.mark.parametrize("annotation", [Phone, list[Phone], Phones, Phone | None])
def test_a_value_without_a_field_name_is_hidden_whole(annotation: Any) -> None:
    assert PiiRedactor.for_type(annotation).redact(["5550123456"]) == REDACTED


def test_graph_types_carry_the_marks() -> None:
    class Holder(BaseModel):
        person: Annotated[Person, "note"]
        phones: list[Phone]
        note: str

    (holder, person) = sorted(type_defs_from_model("acme", Holder), key=lambda t: t.qualified_name)

    assert {n for n, f in holder.fields.items() if f.pii} == {"phones"}
    assert {n for n, f in person.fields.items() if f.pii} == {"name"}
