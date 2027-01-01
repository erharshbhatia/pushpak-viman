"""What the builder shows instead of engine names: operation titles, groups, identity
inputs and business error labels on `OperationSpec`, input labels from the request model, and
enum value labels, carried through `ToolSignature` and the graph types."""

from enum import StrEnum
from typing import Literal

import pytest
from pydantic import BaseModel, Field

from engine.graph.model_types import VALUE_LABELS_KEY, type_defs_from_model
from engine.graph.tools import OpClass
from engine.graph.types import EnumType, ListType
from engine.tools.catalog import tool_signature
from engine.tools.sdk import OperationSpec, value_labels
from tests.tools.toy import CreateRequest, Item


@value_labels({"OPEN": "Open", "SHUT": "Closed"})
class Gate(StrEnum):
    OPEN = "OPEN"
    SHUT = "SHUT"


class GateRequest(BaseModel):
    site: str = Field(title="Site", description="Where the gate is.")
    gate: Gate = Field(title="Gate state")
    gates: list[Gate] = []
    mode: Literal["A", "B"] = Field(
        default="A", json_schema_extra={VALUE_LABELS_KEY: {"A": "Automatic", "B": "By hand"}}
    )
    note: str | None = None


def spec(**fields: object) -> OperationSpec:
    base: dict[str, object] = {
        "name": "gates.set",
        "op_class": OpClass.WRITE_IDEMPOTENT,
        "request": GateRequest,
        "response": None,
    }
    return OperationSpec(**{**base, **fields})  # type: ignore[arg-type]


def test_labels_travel_from_the_spec_and_the_request_model_to_the_signature() -> None:
    signature = tool_signature(
        spec(
            title="Open or close a gate",
            description="Sets a gate.",
            group="Gates",
            identity_inputs=("site", "gate"),
            business_errors=frozenset({"LOCKED"}),
            business_error_labels={"LOCKED": "The gate is locked"},
        ),
        "acme",
    )

    assert (signature.title, signature.description, signature.group) == (
        "Open or close a gate",
        "Sets a gate.",
        "Gates",
    )
    assert signature.identity_inputs == ("site", "gate")
    assert signature.business_error_labels == {"LOCKED": "The gate is locked"}
    inputs = signature.inputs
    assert (inputs["site"].title, inputs["site"].description) == ("Site", "Where the gate is.")
    assert inputs["gate"].enum_labels == {"OPEN": "Open", "SHUT": "Closed"}
    assert isinstance(inputs["gates"].type, ListType)
    assert inputs["gates"].enum_labels == {"OPEN": "Open", "SHUT": "Closed"}
    assert inputs["mode"].enum_labels == {"A": "Automatic", "B": "By hand"}
    assert (inputs["note"].title, inputs["note"].enum_labels) == (None, {})


def test_labels_are_optional_and_not_part_of_the_type() -> None:
    plain = tool_signature(spec(), "acme")
    assert (plain.title, plain.group, plain.identity_inputs) == (None, None, ())
    assert plain.business_error_labels == {}

    (labelled,) = type_defs_from_model("acme", GateRequest)
    assert isinstance(labelled.fields["gate"].type, EnumType)
    unlabelled = labelled.fields["gate"].__class__(
        "gate", labelled.fields["gate"].type, required=True
    )
    assert unlabelled == labelled.fields["gate"]  # a label never changes the type


def test_identity_inputs_name_request_fields_of_a_read_or_a_write() -> None:
    read = spec(op_class=OpClass.READ, identity_inputs=("site",))
    assert tool_signature(read, "acme").identity_inputs == ("site",)
    with pytest.raises(ValueError, match="not request fields"):
        OperationSpec(
            name="x.create",
            op_class=OpClass.WRITE_IDEMPOTENT,
            request=CreateRequest,
            response=Item,
            identity_inputs=("item", "quantity"),
        )


def test_error_labels_only_for_declared_codes() -> None:
    with pytest.raises(ValueError, match="undeclared business errors"):
        spec(business_error_labels={"LOCKED": "The gate is locked"})


def test_every_enum_value_needs_exactly_one_label() -> None:
    with pytest.raises(ValueError, match="missing for \\['SHUT'\\]"):

        @value_labels({"OPEN": "Open"})
        class Half(StrEnum):
            OPEN = "OPEN"
            SHUT = "SHUT"

    with pytest.raises(ValueError, match="unknown \\['AJAR'\\]"):

        @value_labels({"OPEN": "Open", "SHUT": "Closed", "AJAR": "Ajar"})
        class Extra(StrEnum):
            OPEN = "OPEN"
            SHUT = "SHUT"
