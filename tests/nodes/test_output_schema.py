"""Output schemas built from graph types (`EXTRACT`, model-assisted slot extraction)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError
from ruamel.yaml import YAML

from engine.expr.cel_adapter import CelExpressionEngine
from engine.expr.functions import builtin_functions
from engine.graph.compiler import CompileEnv, compile_graph
from engine.graph.jinja_syntax import JinjaTemplateSyntax
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.spec.nodes.extract import ExtractSpec
from engine.graph.types import TypeDef
from engine.nodes.output_schema import (
    SchemaError,
    build_output_model,
    build_slot_model,
    output_value,
)

GRAPHS = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "demo_graphs"

TYPES = {
    "local.Reading": TypeDef.of(
        "local.Reading",
        {
            "kind": "enum[ACTUAL, ESTIMATED]",
            "value": "decimal",
            "taken_on": "date?",
            "taken_at": "datetime?",
            "window": "duration?",
            "notes": "list<string>?",
            "extra": "map<string, int>?",
            "source": "local.Source?",
            "schema": "string?",
        },
    ),
    "local.Source": TypeDef.of("local.Source", {"label": "string"}),
    "local.Loop": TypeDef.of("local.Loop", {"next": "local.Loop?"}),
    "local.Foreign": TypeDef.of("local.Foreign", {"account": "vendor.Account"}),
}


def model(name: str) -> type[BaseModel]:
    built = build_output_model(name, TYPES)
    assert not isinstance(built, SchemaError), built
    return built


def test_fields_keep_their_graph_names_and_requiredness() -> None:
    schema = model("local.Reading").model_json_schema()
    assert schema["required"] == ["kind", "value"]
    assert schema["properties"]["kind"]["enum"] == ["ACTUAL", "ESTIMATED"]
    # A field named like a BaseModel attribute still works (positional Python names).
    assert "schema" in schema["properties"]


def test_output_values_are_plain_values_without_absent_fields() -> None:
    instance = model("local.Reading").model_validate(
        {
            "kind": "ACTUAL",
            "value": 12.5,
            "taken_on": "2026-09-01",
            "window": "PT15M",
            "source": {"label": "photo"},
            "schema": "x",
        }
    )
    assert output_value(instance) == {
        "kind": "ACTUAL",
        "value": Decimal("12.5"),
        "taken_on": "2026-09-01",
        "window": timedelta(minutes=15),
        "source": {"label": "photo"},
        "schema": "x",
    }


def test_values_outside_an_enum_are_rejected() -> None:
    with pytest.raises(ValidationError):
        model("local.Reading").model_validate({"kind": "GUESSED", "value": 1})


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("local.Missing", "not a type of this graph"),
        ("local.Loop", "recursive"),
        ("local.Foreign", "vendor.Account"),
    ],
)
def test_unsupported_types_are_schema_errors(name: str, message: str) -> None:
    built = build_output_model(name, TYPES)
    assert isinstance(built, SchemaError)
    assert message in built.message


def test_slot_models_ask_for_found_and_a_typed_value() -> None:
    slot = build_slot_model("enum[HOME, BUSINESS]", {})
    assert not isinstance(slot, SchemaError)
    answer = slot.model_validate({"found": True, "value": "HOME"})
    assert output_value(answer) == {"found": True, "value": "HOME"}
    assert isinstance(build_slot_model("not a type!", {}), SchemaError)


def _extract_nodes(path: Path) -> list[tuple[str, ExtractSpec, dict[str, TypeDef]]]:
    spec = parse_graph_spec(YAML(typ="safe").load(path.read_text()), SourceMap.empty())
    assert isinstance(spec, GraphSpec), spec
    # Compiled without the connector hook: only the local types are needed here.
    compiled = compile_graph(
        spec, CompileEnv(CelExpressionEngine(builtin_functions()), JinjaTemplateSyntax())
    )
    return [
        (node_id, node.spec, dict(compiled.local_types))
        for node_id, node in compiled.nodes.items()
        if isinstance(node.spec, ExtractSpec)
    ]


@pytest.mark.parametrize("graph_id", ["investigate_slow_job", "check_hardware"])
def test_every_text_extract_schema_of_the_demo_graphs_builds(graph_id: str) -> None:
    nodes = _extract_nodes(GRAPHS / graph_id / "graph.yaml")
    assert nodes
    for node_id, node, types in nodes:
        built = build_output_model(node.schema_, types)
        assert not isinstance(built, SchemaError), (graph_id, node_id, built)
        # Every such schema carries a required `confidence` for `min_confidence` gating.
        assert node.min_confidence is not None
        assert "confidence" in built.model_json_schema()["required"]


def test_datetimes_must_carry_an_offset() -> None:
    with pytest.raises(ValidationError):
        model("local.Reading").model_validate(
            {"kind": "ACTUAL", "value": 1, "taken_at": "2026-09-01T10:00:00"}
        )
    aware = model("local.Reading").model_validate(
        {"kind": "ACTUAL", "value": 1, "taken_at": "2026-09-01T10:00:00+05:30"}
    )
    value = output_value(aware)
    assert isinstance(value, dict)
    assert value["taken_at"] == datetime(2026, 9, 1, 10, tzinfo=timezone(timedelta(hours=5.5)))
