"""Tracing port: spans for turns, conversation starts, wakes, event and record
intake, routing, visits, and model calls.

Pure Python, no vendor. `NoOpTracer` is the default; the Langfuse adapter
(`langfuse_tracer`) is chosen by `bootstrap` only. Tracing observes and never decides: a
tracer must not raise, block, or change a result. Spans read and
write the same IDs as logs (`trace_ids.TraceIds`).
"""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

type Attribute = str | int | float | bool | None


class SpanKind(StrEnum):
    TURN = "TURN"
    """Root span of one inbound customer turn."""
    WAKE = "WAKE"
    """Root span of a timer, signal, or recovery wake in the worker."""
    OPENING = "OPENING"
    """Root span of a conversation start (the greeting, before any customer turn)."""
    INTAKE = "INTAKE"
    """Root span of something that arrived outside a turn: one webhook event, or a channel
    record that was ignored, retried, or dead-lettered. Never carries the body."""
    ROUTE = "ROUTE"
    """What the conversation did with a turn's plan: the run it started, resumed, or delivered
    to, or the reply it gave itself."""
    VISIT = "VISIT"
    GENERATION = "GENERATION"
    """One model call or agent run."""
    TOOL = "TOOL"
    """One tool read, write, or agent tool call."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SpanSpec:
    """What a span is about. `input` carries message or prompt text: the tracer sends it only
    when content capture is on, and masks identifiers when masking is on."""

    kind: SpanKind
    name: str
    trace_key: str | None = None
    """Seed of a root span's trace id: the same key lands in the same trace (retried turns)."""
    origin_trace_key: str | None = None
    """The `trace_key` of the root span this one follows from (a wake's turn). The tracer
    records that trace's id as `origin_trace_id` metadata; the two stay separate traces."""
    session_id: str | None = None
    user_key: str | None = None
    tags: Sequence[str] = ()
    metadata: Mapping[str, Attribute] = field(default_factory=dict)
    input: str | None = None
    model: str | None = None


class SpanHandle(Protocol):
    """Update the open span. Every call is safe and silent on failure."""

    def update(
        self,
        *,
        output: str | None = None,
        metadata: Mapping[str, Attribute] | None = None,
        usage: Mapping[str, int] | None = None,
        error: str | None = None,
        error_detail: str | None = None,
        model: str | None = None,
        tags: Sequence[str] | None = None,
    ) -> None:
        """`error` marks the span failed. It is a short category or exception type and is
        always sent, so it must never carry customer text; `error_detail` is the free text
        behind it, sent only when content capture is on and masked when masking is on.
        `tags` adds trace tags (root spans only; ignored elsewhere)."""
        ...


class Tracer(Protocol):
    def span(self, spec: SpanSpec) -> AbstractContextManager[SpanHandle]:
        """Open a span for the block. Nests under the span open in the current context. An
        exception in the block marks the span failed (with the exception type) and propagates
        unchanged."""
        ...

    async def aclose(self) -> None:
        """Flush pending spans and release resources, bounded; never raises."""
        ...


class _NoOpHandle:
    def update(
        self,
        *,
        output: str | None = None,
        metadata: Mapping[str, Attribute] | None = None,
        usage: Mapping[str, int] | None = None,
        error: str | None = None,
        error_detail: str | None = None,
        model: str | None = None,
        tags: Sequence[str] | None = None,
    ) -> None:
        return None


NOOP_HANDLE: SpanHandle = _NoOpHandle()


class NoOpTracer:
    """Records nothing. The default when tracing is off."""

    @contextmanager
    def span(self, spec: SpanSpec) -> Iterator[SpanHandle]:
        yield NOOP_HANDLE

    async def aclose(self) -> None:
        return None
