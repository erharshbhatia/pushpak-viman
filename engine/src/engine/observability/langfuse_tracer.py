"""The Langfuse tracing adapter: the only module that imports `langfuse` and `opentelemetry`.

Every call into the SDK is guarded: a tracing fault is logged and the traced work carries on
unchanged. Spans go out on the SDK's background batch thread through an isolated
`TracerProvider`, so global OpenTelemetry (and Google ADK's own spans) stay out of Langfuse.

The SDK keeps one client per public key for the whole process, so tracers built with the same
key share it: only the last one to close shuts it down, the others only flush. Flush, shutdown
and the startup connection check run on daemon threads, so a stuck SDK call can never hold the
event loop, a default-executor thread, or process exit.
"""

import asyncio
import threading
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from typing import Any

from langfuse import Langfuse, LangfuseOtelSpanAttributes, propagate_attributes
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, TraceIdRatioBased

from engine.observability.logging import get_logger
from engine.observability.masking import mask_text, mask_value, user_id_for
from engine.observability.tracing import (
    NOOP_HANDLE,
    Attribute,
    SpanHandle,
    SpanKind,
    SpanSpec,
)

log = get_logger(__name__)

_FLUSH_TIMEOUT_S = 10.0
_REJECTED_STATUSES = (401, 403)

_registry_lock = threading.Lock()
_open_tracers: dict[str, int] = {}
"""Open tracers per public key (the SDK's sharing key)."""
_checked: set[tuple[str, str]] = set()
"""(host, public key) pairs whose connection check has started: one check per process."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LangfuseConfig:
    public_key: str
    secret_key: str
    host: str
    sample_rate: float = 1.0
    capture_content: bool = True
    mask_identifiers: bool = True
    user_hash_salt: str = ""
    environment: str | None = None
    release: str | None = None
    tenant_id: str | None = None
    """Tagged `tenant:<id>` on every trace."""


_OBSERVATION_TYPES = {SpanKind.GENERATION: "generation", SpanKind.TOOL: "tool"}
_ROOT_KINDS = frozenset({SpanKind.TURN, SpanKind.WAKE, SpanKind.OPENING, SpanKind.INTAKE})
"""Kinds that start a trace: they carry the session, the user and the trace tags."""


def build_langfuse_client(
    config: LangfuseConfig, *, span_exporter: SpanExporter | None = None
) -> Langfuse:
    """The SDK client: explicit values only (the SDK's `LANGFUSE_*` variables are not read by
    us), an isolated tracer provider, and the configured sampling."""
    return Langfuse(
        public_key=config.public_key,
        secret_key=config.secret_key,
        host=config.host,
        sample_rate=config.sample_rate,
        environment=config.environment,
        release=config.release,
        tracer_provider=TracerProvider(
            sampler=ALWAYS_ON if config.sample_rate >= 1 else TraceIdRatioBased(config.sample_rate)
        ),
        span_exporter=span_exporter,
    )


class LangfuseTracer:
    def __init__(self, client: Langfuse, config: LangfuseConfig) -> None:
        self._client = client
        self._config = config
        self._closed = False
        with _registry_lock:
            _open_tracers[config.public_key] = _open_tracers.get(config.public_key, 0) + 1

    @contextmanager
    def span(self, spec: SpanSpec) -> Iterator[SpanHandle]:
        stack = ExitStack()
        handle: SpanHandle = NOOP_HANDLE
        try:
            handle = self._open(stack, spec)
        except Exception:
            log.warning("tracing.open_failed", span=spec.name, exc_info=True)
            self._close(stack)
            stack = ExitStack()
        try:
            yield handle
        except BaseException as error:
            handle.update(error=type(error).__name__, error_detail=str(error))
            self._close(stack)
            raise
        self._close(stack)

    async def aclose(self) -> None:
        """Flush, and shut the SDK client down when no other open tracer shares it. Waits at
        most `_FLUSH_TIMEOUT_S`; a second call does nothing."""
        if self._closed:
            return
        self._closed = True
        try:
            is_last = self._release()
            loop = asyncio.get_running_loop()
            done: asyncio.Future[None] = loop.create_future()

            def settle(error: Exception | None) -> None:
                if done.done():  # the wait timed out or was cancelled
                    return
                if error is None:
                    done.set_result(None)
                else:
                    done.set_exception(error)

            def work() -> None:
                error: Exception | None = None
                try:
                    self._shutdown(shutdown_client=is_last)
                except Exception as caught:
                    error = caught
                # The loop may have closed while the flush was still running.
                with suppress(RuntimeError):
                    loop.call_soon_threadsafe(settle, error)

            threading.Thread(target=work, name="tracing-flush", daemon=True).start()
            await asyncio.wait_for(done, _FLUSH_TIMEOUT_S)
        except Exception:
            log.warning("tracing.flush_failed", exc_info=True)

    def verify_in_background(self) -> None:
        """Check the keys and host once per process on a daemon thread and log one warning
        when they do not work. Returns at once; never raises; nothing waits on the check (the
        SDK bounds its own HTTP call)."""
        try:
            key = (self._config.host, self._config.public_key)
            with _registry_lock:
                if key in _checked:
                    return
                _checked.add(key)
            threading.Thread(target=self._verify, name="tracing-check", daemon=True).start()
        except Exception:
            log.warning("tracing.check_not_started", exc_info=True)

    # --- internals -------------------------------------------------------------------------

    def _verify(self) -> None:
        host = self._config.host
        try:
            try:
                accepted = bool(self._client.auth_check())
            except Exception as error:
                status = getattr(error, "status_code", None)
                rejected = status in _REJECTED_STATUSES
                # Only the error type and status are logged: an SDK message may echo a key.
                log.warning(
                    "tracing.check_failed",
                    reason="keys rejected" if rejected else "host unreachable or check failed",
                    host=host,
                    status=status,
                    error=type(error).__name__,
                )
                return
            if accepted:
                log.info("tracing.check_passed", host=host)
            else:
                log.warning("tracing.check_failed", reason="check did not run", host=host)
        except Exception:  # logging itself failed: a daemon thread must still end quietly
            pass

    def _release(self) -> bool:
        """Count this tracer out; true when no other open tracer shares the SDK client."""
        key = self._config.public_key
        with _registry_lock:
            remaining = _open_tracers.get(key, 1) - 1
            if remaining > 0:
                _open_tracers[key] = remaining
                return False
            _open_tracers.pop(key, None)
            return True

    def _shutdown(self, *, shutdown_client: bool) -> None:
        self._client.flush()
        if shutdown_client:
            self._client.shutdown()

    @staticmethod
    def _close(stack: ExitStack) -> None:
        try:
            stack.close()
        except Exception:
            log.warning("tracing.close_failed", exc_info=True)

    def _open(self, stack: ExitStack, spec: SpanSpec) -> SpanHandle:
        config = self._config
        is_root = spec.kind in _ROOT_KINDS
        tags: list[str] = []
        if is_root:
            session = spec.session_id
            user = (
                user_id_for(spec.user_key, salt=config.user_hash_salt, mask=config.mask_identifiers)
                if spec.user_key
                else None
            )
            tags = [*spec.tags, *([f"tenant:{config.tenant_id}"] if config.tenant_id else [])]
            stack.enter_context(
                propagate_attributes(
                    session_id=session,
                    user_id=user,
                    tags=tags or None,
                    trace_name=spec.name,
                )
            )
        trace_context = None
        if spec.trace_key and not trace.get_current_span().get_span_context().is_valid:
            trace_context = {"trace_id": self._client.create_trace_id(seed=spec.trace_key)}
        # The SDK types `as_type` as overloads per literal; one call serves both kinds.
        start: Any = self._client.start_as_current_observation
        observation = stack.enter_context(
            start(
                trace_context=trace_context,
                name=spec.name,
                as_type=_OBSERVATION_TYPES.get(spec.kind, "span"),
                input=self._text(spec.input),
                metadata=self._opening_metadata(spec) or None,
                model=spec.model,
            )
        )
        # The observation just opened is the current span; only a root span carries trace tags.
        root = (trace.get_current_span(), tuple(tags)) if is_root else None
        return _LangfuseHandle(observation, self, root=root)

    def text(self, value: str | None) -> str | None:
        return self._text(value)

    def metadata(self, values: Mapping[str, Attribute]) -> dict[str, Attribute]:
        """Metadata as sent: string values are masked when masking is on."""
        if not self._config.mask_identifiers:
            return dict(values)
        return {key: mask_value(value) for key, value in values.items()}

    def _opening_metadata(self, spec: SpanSpec) -> dict[str, Attribute]:
        """A span's metadata as sent, plus the id of the trace it follows from (never masked:
        it is our own id, derived the way that trace's own id was)."""
        values = self.metadata(spec.metadata)
        if spec.origin_trace_key:
            values["origin_trace_id"] = self._client.create_trace_id(seed=spec.origin_trace_key)
        return values

    def error_text(self, category: str, detail: str | None) -> str:
        """The status message of a failed span: the category alone when content capture is
        off (an exception or provider message may quote customer data), else with the detail,
        masked when masking is on."""
        if not detail or not self._config.capture_content:
            return category
        return f"{category}: {mask_text(detail) if self._config.mask_identifiers else detail}"

    def _text(self, value: str | None) -> str | None:
        if value is None or not self._config.capture_content:
            return None
        return mask_text(value) if self._config.mask_identifiers else value


class _LangfuseHandle:
    def __init__(
        self,
        observation: object,
        tracer: LangfuseTracer,
        *,
        root: tuple[trace.Span, tuple[str, ...]] | None = None,
    ) -> None:
        self._observation = observation
        self._tracer = tracer
        self._root = root
        """A root span's OpenTelemetry span and the trace tags set on it so far."""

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
        try:
            if tags and self._root is not None:
                span, current = self._root
                merged = tuple(dict.fromkeys((*current, *tags)))
                span.set_attribute(LangfuseOtelSpanAttributes.TRACE_TAGS, merged)
                self._root = (span, merged)
            fields: dict[str, object] = {}
            if (text := self._tracer.text(output)) is not None:
                fields["output"] = text
            if metadata:
                fields["metadata"] = self._tracer.metadata(metadata)
            if usage:
                fields["usage_details"] = dict(usage)
            if model:
                fields["model"] = model
            if error is not None:
                fields["level"] = "ERROR"
                fields["status_message"] = self._tracer.error_text(error, error_detail)
            if fields:
                self._observation.update(**fields)  # type: ignore[attr-defined]
        except Exception:
            log.warning("tracing.update_failed", exc_info=True)
