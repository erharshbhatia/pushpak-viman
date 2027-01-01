"""Tracing decorator for node tool calls: one tool span per read or write a node
makes through its scoped gateway, nested under the visit span. Agent tool calls are traced by
`engine.models.traced.TracingAgentToolset`.

No vendor import: they talk to the `Tracer` port. Evidence (`tool_call` rows) is written by
the gateway underneath and is unchanged; the span carries the outcome, not the provider body.
"""

from collections.abc import Mapping
from datetime import datetime

from engine.graph.tools import Callback
from engine.nodes.ports import ScopedToolGateway
from engine.observability.tracing import SpanKind, SpanSpec, Tracer
from engine.tools.results import ActOutcome, Correlated, Failure, ToolResult


class TracingToolGateway:
    """A `ScopedToolGateway` that opens a tool span around each `call` and `act`."""

    def __init__(self, inner: ScopedToolGateway, tracer: Tracer) -> None:
        self._inner = inner
        self._tracer = tracer

    @property
    def tools(self) -> frozenset[str]:
        return self._inner.tools

    async def call(
        self, name: str, request: Mapping[str, object], *, deadline: datetime | None = None
    ) -> ToolResult:
        spec = SpanSpec(kind=SpanKind.TOOL, name=name, metadata={"mode": "read"})
        with self._tracer.span(spec) as span:
            result = await self._inner.call(name, request, deadline=deadline)
            if isinstance(result, Failure):
                span.update(
                    error=result.category.value,
                    error_detail=result.business_reason,
                    metadata={"attempts": result.evidence.attempts},
                )
            else:
                span.update(
                    metadata={
                        "attempts": result.evidence.attempts,
                        "from_prefetch": result.provenance.from_prefetch,
                        "from_turn": result.provenance.from_turn,
                        "tool_call_id": str(result.tool_call_id) if result.tool_call_id else None,
                    }
                )
            return result

    async def act(
        self,
        name: str,
        request: Mapping[str, object],
        *,
        idempotency_key: str,
        deadline: datetime | None = None,
    ) -> ActOutcome:
        spec = SpanSpec(kind=SpanKind.TOOL, name=name, metadata={"mode": "act"})
        with self._tracer.span(spec) as span:
            outcome = await self._inner.act(
                name, request, idempotency_key=idempotency_key, deadline=deadline
            )
            span.update(
                metadata={"status": outcome.status.value, "replayed": outcome.replayed},
                error=None if outcome.category is None else outcome.category.value,
                error_detail=outcome.business_reason,
            )
            return outcome

    async def correlate(self, *, source: str, key: str) -> Correlated:
        return await self._inner.correlate(source=source, key=key)

    def callbacks(self, name: str) -> tuple[Callback, ...]:
        return self._inner.callbacks(name)
