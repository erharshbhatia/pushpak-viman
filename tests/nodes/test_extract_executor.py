"""`EXTRACT` executor logic: source reading, confidence gating, failure → edge.

Model results are constructed as values (`ModelSuccess` / `ModelFailure`) and passed to the
executor's pure mapping; nothing here fakes a model. The live path is in
`tests/models/test_ai_nodes_live.py`.
"""

from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import BaseModel

from engine.domain.facts import FactSource
from engine.domain.turn import Attachment, Turn, TurnId
from engine.expr.unknown import UNKNOWN, Value
from engine.graph.compiled import CompiledGraph
from engine.graph.spec.nodes.extract import ExtractSpec
from engine.models.port import (
    ModelFailure,
    ModelFailureKind,
    ModelSuccess,
    TextPart,
    Usage,
)
from engine.nodes.base import registered_executors
from engine.nodes.extract import (
    ExtractExecutor,
    Unreadable,
    confidence_label,
    extraction_result,
    read_source,
)
from engine.nodes.output_schema import build_output_model
from engine.nodes.results import Fail, Follow
from tests.nodes.support import ROOT_HEADER, compile_graph, context, fact

GRAPH = (
    ROOT_HEADER
    + """
types:
  Concern:
    fields:
      complaint:      {type: "enum[UNITS_HIGH, AMOUNT_HIGH, UNSURE]"}
      units_disputed: {type: bool, required: false}
      clues:          {type: list<string>, required: false}
      confidence:     {type: decimal}
context:
  concern: {type: string, source: CUSTOMER}
  entry:   {type: local.Concern, source: MODEL}
entry: read
nodes:
  read:
    type: EXTRACT
    from: ctx.concern
    prompt: read_concern
    schema: local.Concern
    min_confidence: 0.5
    save_as: ctx.entry
    edges: {next: done, low_confidence: done, error: done}
  photo:
    type: EXTRACT
    from: turn.attachments[0]
    prompt: read_concern
    schema: local.Concern
    save_as: ctx.entry
    edges: {next: done, low_confidence: done}
  missing_prompt:
    type: EXTRACT
    from: ctx.concern
    prompt: nowhere
    schema: local.Concern
    save_as: ctx.entry
    edges: {next: done, low_confidence: done, error: done}
  done: {type: COMPLETE, outcome: DONE}
prompts:
  read_concern: Classify the complaint.
"""
)


@pytest.fixture(scope="module")
def graph() -> CompiledGraph:
    return compile_graph(GRAPH)


def concern_model(graph: CompiledGraph) -> type[BaseModel]:
    model = build_output_model("local.Concern", graph.local_types)
    assert isinstance(model, type)
    return model


def success(instance: BaseModel) -> ModelSuccess[BaseModel]:
    return ModelSuccess(value=instance, usage=Usage(), model_id="m", finish_reason="STOP")


def spec(graph: CompiledGraph, node_id: str) -> ExtractSpec:
    node = graph.node(node_id).spec
    assert isinstance(node, ExtractSpec)
    return node


def test_extract_is_registered() -> None:
    assert isinstance(registered_executors()[ExtractSpec], ExtractExecutor)


def test_text_sources_become_one_text_part() -> None:
    assert read_source("  my hours doubled  ") == (TextPart("my hours doubled"),)


@pytest.mark.parametrize(
    ("value", "label"),
    [
        ("   ", "error"),
        ({"media_type": "image/jpeg", "sha256": "ab", "size_bytes": 3}, "error"),
        (42, "error"),
    ],
)
def test_unreadable_sources_name_their_edge(value: Value, label: str) -> None:
    result = read_source(value)
    assert isinstance(result, Unreadable)
    assert result.label == label


def test_an_unknown_source_prefers_the_unknown_edge() -> None:
    result = read_source(UNKNOWN)
    assert isinstance(result, Unreadable)
    assert result.label == "unknown"


@pytest.mark.parametrize(
    ("value", "threshold", "label"),
    [
        ({"confidence": Decimal("0.8")}, 0.5, "next"),
        ({"confidence": Decimal("0.5")}, 0.5, "next"),
        ({"confidence": Decimal("0.49")}, 0.5, "low_confidence"),
        ({"confidence": 1}, 0.9, "next"),
        ({"complaint": "UNSURE"}, 0.5, "low_confidence"),
        ({"confidence": True}, 0.5, "low_confidence"),
        ({"confidence": Decimal("0.1")}, None, "next"),
        ("not a record", 0.5, "low_confidence"),
    ],
)
def test_confidence_gating(value: Value, threshold: float | None, label: str) -> None:
    assert confidence_label(value, threshold) == label


def test_a_confident_result_is_saved_with_model_provenance(graph: CompiledGraph) -> None:
    model = concern_model(graph)
    instance = model.model_validate({"complaint": "UNITS_HIGH", "confidence": 0.9, "clues": ["x"]})
    ctx = context(graph, "read", ctx={"concern": fact("hours doubled")})

    result = extraction_result(spec(graph, "read"), ctx, success(instance))

    assert isinstance(result, Follow)
    assert result.label == "next"
    expected = {"complaint": "UNITS_HIGH", "clues": ["x"], "confidence": Decimal("0.9")}
    assert result.output == expected
    saved = result.writes["ctx.entry"]
    assert saved is not None
    assert saved.value == expected
    assert saved.provenance.source is FactSource.MODEL
    assert result.audit["model_id"] == "m"


def test_a_low_confidence_result_takes_its_edge_without_saving(graph: CompiledGraph) -> None:
    instance = concern_model(graph).model_validate({"complaint": "UNSURE", "confidence": 0.2})
    ctx = context(graph, "read")

    result = extraction_result(spec(graph, "read"), ctx, success(instance))

    assert isinstance(result, Follow)
    assert result.label == "low_confidence"
    assert result.writes == {}
    assert result.output == {"complaint": "UNSURE", "confidence": Decimal("0.2")}


@pytest.mark.parametrize("kind", list(ModelFailureKind))
def test_every_typed_failure_takes_the_error_edge(
    graph: CompiledGraph, kind: ModelFailureKind
) -> None:
    ctx = context(graph, "read")
    failure = ModelFailure(kind=kind, detail="boom")

    result = extraction_result(spec(graph, "read"), ctx, failure)

    assert isinstance(result, Follow)
    assert result.label == "error"
    assert result.audit["failure"] == kind.value
    assert result.writes == {}


def test_a_failure_without_an_error_edge_fails_the_traversal(graph: CompiledGraph) -> None:
    ctx = context(graph, "photo")
    failure = ModelFailure(kind=ModelFailureKind.TIMEOUT, detail="slow")

    result = extraction_result(spec(graph, "photo"), ctx, failure)

    assert isinstance(result, Fail)
    assert "TIMEOUT" in result.reason


async def test_without_model_access_the_node_takes_the_error_edge(graph: CompiledGraph) -> None:
    ctx = context(graph, "read", ctx={"concern": fact("hours doubled")})

    result = await ExtractExecutor().execute(spec(graph, "read"), ctx)

    assert isinstance(result, Follow)
    assert result.label == "error"
    assert result.audit["reason"] == "no model gateway is wired"


async def test_an_unknown_prompt_takes_the_error_edge(graph: CompiledGraph) -> None:
    ctx = context(graph, "missing_prompt", ctx={"concern": fact("hours doubled")})

    result = await ExtractExecutor().execute(spec(graph, "missing_prompt"), ctx)

    assert isinstance(result, Follow)
    assert result.label == "error"
    assert "nowhere" in str(result.audit["reason"])


async def test_an_empty_source_takes_the_error_edge(graph: CompiledGraph) -> None:
    ctx = context(graph, "read", ctx={"concern": fact("")})

    result = await ExtractExecutor().execute(spec(graph, "read"), ctx)

    assert isinstance(result, Follow)
    assert result.label == "error"


async def test_an_image_source_without_an_error_edge_fails_cleanly(graph: CompiledGraph) -> None:
    photo = Turn(
        id=TurnId(UUID(int=5)),
        attachments=(Attachment(media_type="image/jpeg", sha256="ab", size_bytes=10),),
    )
    ctx = context(graph, "photo", answer=photo)

    result = await ExtractExecutor().execute(spec(graph, "photo"), ctx)

    assert isinstance(result, Fail)
    assert "vision EXTRACT is not implemented" in result.reason
