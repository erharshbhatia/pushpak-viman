"""`EXTRACT`: the model fills a graph type from text (graph-format §6.4).

The source is `from` (a text value, e.g. a customer's answer kept in `ctx`); the prompt is the
graph's `prompts.<prompt>`; the output schema is built from the graph's `schema` type. Edges:
`next` (saved to `save_as` with source `MODEL`), `low_confidence` (the output's `confidence`
is below `min_confidence`, or missing), `error` (a typed model failure, an unreadable source,
or a schema the model can't be given). The output is the visit's `result` (stored with the
visit), so a resumed traversal never asks the model again for a completed visit. Image sources
(`turn.attachments[0]`) follow `error`: attachment content is not stored and vision `EXTRACT` is not
implemented.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

from pydantic import BaseModel

from engine.domain.facts import FactSource
from engine.domain.values import JsonValue
from engine.expr.unknown import Unknown, Value
from engine.graph.compiled import CompiledGraph
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.extract import ExtractSpec
from engine.models.port import (
    ContentPart,
    ModelFailure,
    ModelPurpose,
    ModelResult,
    ModelSuccess,
    TextPart,
)
from engine.models.tiers import Tier
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.output_schema import SchemaError, build_output_model, output_value
from engine.nodes.ports import NodeModelRequest
from engine.nodes.results import Fail, Follow, NodeResult

NEXT = "next"
LOW_CONFIDENCE = "low_confidence"
ERROR = "error"
UNKNOWN_LABEL = "unknown"
CONFIDENCE_FIELD = "confidence"


@dataclass(frozen=True, slots=True)
class Unreadable:
    """The source can't be sent to the model; `label` is the edge to follow."""

    reason: str
    label: str = ERROR


@register_node
class ExtractExecutor:
    spec: ClassVar[type[NodeSpecBase]] = ExtractSpec

    def __init__(self) -> None:
        # Published graph versions are immutable, so a schema built once per
        # (graph@version, type) stays valid.
        self._schemas: dict[tuple[str, str], type[BaseModel] | SchemaError] = {}

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, ExtractSpec)
        source = read_source(ctx.evaluate("from"))
        if isinstance(source, Unreadable):
            return leave_by_failure(ctx, source.reason, label=source.label)
        instructions = ctx.graph.spec.prompts.get(node.prompt)
        if instructions is None:
            return leave_by_failure(ctx, f"the graph has no prompt '{node.prompt}'")
        schema = self._schema(ctx.graph, node.schema_)
        if isinstance(schema, SchemaError):
            return leave_by_failure(ctx, schema.message)
        models = ctx.models
        if models is None:
            return leave_by_failure(ctx, "no model gateway is wired")
        result = await models.structured(
            NodeModelRequest(
                tier=Tier.UNDERSTANDING,
                purpose=ModelPurpose.EXTRACT,
                prompt_ref=f"{ctx.graph.ref}:{node.prompt}",
                output_schema=schema,
                instructions=instructions,
                context=source,
            )
        )
        return extraction_result(node, ctx, result)

    def _schema(self, graph: CompiledGraph, type_name: str) -> type[BaseModel] | SchemaError:
        key = (str(graph.ref), type_name)
        cached = self._schemas.get(key)
        if cached is None:
            cached = build_output_model(type_name, graph.local_types)
            self._schemas[key] = cached
        return cached


def read_source(value: Value | Unknown) -> tuple[ContentPart, ...] | Unreadable:
    """The content parts for the model, or why the source can't be read."""
    if isinstance(value, Unknown):
        return Unreadable("the source value is UNKNOWN", label=UNKNOWN_LABEL)
    if isinstance(value, str):
        text = value.strip()
        return (TextPart(text),) if text else Unreadable("the source text is empty")
    if isinstance(value, dict) and "media_type" in value:
        return Unreadable(
            "image extraction is not available: attachment content is not stored "
            "and vision EXTRACT is not implemented"
        )
    return Unreadable(f"cannot extract from a {type(value).__name__} value")


def extraction_result[T: BaseModel](
    node: ExtractSpec, ctx: NodeContext, result: ModelResult[T]
) -> NodeResult:
    """Map a model result to the node's edge: typed failure → `error`; below
    `min_confidence` → `low_confidence`; otherwise `next` with the value saved."""
    match result:
        case ModelFailure(kind=kind, detail=detail):
            return leave_by_failure(
                ctx, f"model call failed: {kind.value}: {detail}", audit={"failure": kind.value}
            )
        case ModelSuccess(value=instance):
            value = output_value(instance)
            audit: dict[str, JsonValue] = {
                "model_id": result.model_id,
                "finish_reason": result.finish_reason,
                "repaired": result.repaired,
            }
            label = confidence_label(value, node.min_confidence)
            if label == LOW_CONFIDENCE:
                return Follow(LOW_CONFIDENCE, output=value, audit=audit)
            fact = ctx.new_fact(node.save_as, value, source=FactSource.MODEL)
            return Follow(NEXT, writes={node.save_as: fact}, output=value, audit=audit)


def confidence_label(value: Value, min_confidence: float | None) -> str:
    """`next` unless `min_confidence` is set and the output's `confidence` is below it or
    missing (a missing confidence never passes a threshold)."""
    if min_confidence is None:
        return NEXT
    confidence = value.get(CONFIDENCE_FIELD) if isinstance(value, dict) else None
    if isinstance(confidence, bool) or not isinstance(confidence, int | float | Decimal):
        return LOW_CONFIDENCE
    return NEXT if Decimal(str(confidence)) >= Decimal(str(min_confidence)) else LOW_CONFIDENCE


def leave_by_failure(
    ctx: NodeContext,
    reason: str,
    *,
    label: str = ERROR,
    audit: Mapping[str, JsonValue] | None = None,
) -> NodeResult:
    """Follow `label` (`error`, or `unknown`) with the reason in the visit audit. A label the
    node doesn't declare falls back to `error`; without an `error` edge the traversal fails
    with the reason (the edge is optional for `EXTRACT`)."""
    details: dict[str, JsonValue] = {"reason": reason, **(audit or {})}
    for candidate in (label, ERROR):
        if candidate in ctx.node.edges:
            return Follow(candidate, audit=details)
    return Fail(f"EXTRACT '{ctx.node.id}': {reason}")
