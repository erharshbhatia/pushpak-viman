"""Tracing decorators for the model ports: one generation span per model call or
agent run, nested under the visit or turn span open in the caller's context.

No vendor import: they wrap `ModelClient` / `AgentRunner` and talk to the `Tracer` port. The
`model_call` audit rows are written by the adapters underneath and are unchanged.
"""

from collections.abc import Mapping, Sequence

from pydantic import BaseModel

from engine.models.port import (
    AgentFailure,
    AgentRequest,
    AgentResult,
    AgentRunner,
    Capabilities,
    ImagePart,
    ModelCallScope,
    ModelClient,
    ModelFailure,
    ModelResult,
    StructuredRequest,
    TextPart,
    Usage,
)
from engine.models.toolset import (
    AgentToolFailure,
    AgentToolResult,
    AgentToolset,
    AgentToolSpec,
)
from engine.observability.tracing import Attribute, SpanKind, SpanSpec, Tracer


class TracingModelClient:
    def __init__(self, inner: ModelClient, tracer: Tracer) -> None:
        self._inner = inner
        self._tracer = tracer

    @property
    def capabilities(self) -> Capabilities:
        return self._inner.capabilities

    async def structured[T: BaseModel](self, req: StructuredRequest[T]) -> ModelResult[T]:
        spec = SpanSpec(
            kind=SpanKind.GENERATION,
            name=req.scope.purpose.value,
            metadata=_scope_metadata(req.scope, tier=req.tier.value),
            input=_structured_input(req),
        )
        with self._tracer.span(spec) as span:
            result = await self._inner.structured(req)
            if isinstance(result, ModelFailure):
                span.update(
                    error=result.kind.value,
                    error_detail=result.detail,
                    usage=usage_details(result.usage),
                    model=result.model_id or None,
                    metadata={"stop_reason": result.finish_reason},
                )
            else:
                span.update(
                    output=result.value.model_dump_json(),
                    usage=usage_details(result.usage),
                    model=result.model_id or None,
                    metadata={"stop_reason": result.finish_reason, "repaired": result.repaired},
                )
            return result


class TracingAgentRunner:
    def __init__(self, inner: AgentRunner, tracer: Tracer) -> None:
        self._inner = inner
        self._tracer = tracer

    @property
    def capabilities(self) -> Capabilities:
        return self._inner.capabilities

    async def run[T: BaseModel](self, req: AgentRequest[T], tools: AgentToolset) -> AgentResult[T]:
        spec = SpanSpec(
            kind=SpanKind.GENERATION,
            name=f"{req.scope.purpose.value}:agent",
            metadata={
                **_scope_metadata(req.scope, tier=req.tier.value),
                **({"model_override": req.model.model_id} if req.model is not None else {}),
            },
            input=f"{req.instructions}\n\n{req.input}",
        )
        with self._tracer.span(spec) as span:
            result = await self._inner.run(req, TracingAgentToolset(tools, self._tracer))
            calls = ",".join(call.name for call in result.tool_calls)
            if isinstance(result, AgentFailure):
                span.update(
                    error=result.kind.value,
                    error_detail=result.detail,
                    usage=usage_details(result.usage),
                    model=result.model_id or None,
                    metadata={"tool_calls": calls},
                )
            else:
                span.update(
                    output=result.value.model_dump_json(),
                    usage=usage_details(result.usage),
                    model=result.model_id or None,
                    metadata={
                        "tool_calls": calls,
                        "model_calls": result.model_calls,
                        "used_fallback": result.used_fallback,
                    },
                )
            return result


class TracingAgentToolset:
    """An `AgentToolset` that opens a tool span around each call the agent makes, nested under
    the run's generation span."""

    def __init__(self, inner: AgentToolset, tracer: Tracer) -> None:
        self._inner = inner
        self._tracer = tracer

    def specs(self) -> Sequence[AgentToolSpec]:
        return self._inner.specs()

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        spec = SpanSpec(
            kind=SpanKind.TOOL, name=name, metadata={"mode": "agent"}, input=args.model_dump_json()
        )
        with self._tracer.span(spec) as span:
            result = await self._inner.call(name, args)
            if isinstance(result, AgentToolFailure):
                span.update(error=result.code, error_detail=result.message)
            if result.evidence_ref is not None:
                span.update(metadata={"tool_call_id": result.evidence_ref})
            return result


def usage_details(usage: Usage) -> dict[str, int]:
    """`Usage` as Langfuse usage keys (zero counters left out). The keys do not overlap, so
    Langfuse can price each one: `Usage.input_tokens` includes the cached tokens (Gemini's
    prompt count does), so `input` is sent without them; thinking tokens are not part of
    `Usage.output_tokens` and go out as their own key. `total` is every token once."""
    cached = min(usage.cached_tokens, usage.input_tokens)
    details = {
        "input": usage.input_tokens - cached,
        "input_cached_tokens": cached,
        "output": usage.output_tokens,
        "output_reasoning_tokens": usage.thinking_tokens,
        "total": usage.input_tokens + usage.output_tokens + usage.thinking_tokens,
    }
    return {key: value for key, value in details.items() if value}


def _scope_metadata(scope: ModelCallScope, *, tier: str) -> Mapping[str, Attribute]:
    metadata: dict[str, Attribute] = {
        "tier": tier,
        "prompt_ref": scope.prompt_ref,
        "tenant": scope.tenant_id,
        "visit_seq": scope.visit_seq,
    }
    if scope.traversal_id is not None:
        metadata["traversal_id"] = str(scope.traversal_id)
    return {key: value for key, value in metadata.items() if value is not None}


def _structured_input[T: BaseModel](req: StructuredRequest[T]) -> str:
    parts = [req.system_prompt or "", req.instructions]
    for part in req.context:
        if isinstance(part, TextPart):
            parts.append(part.text)
        elif isinstance(part, ImagePart):
            parts.append(f"[image {part.mime_type}, {len(part.data)} bytes]")
    return "\n\n".join(text for text in parts if text)
