"""The root `WAKE` span of one worker wake, opened only when the wake has work.

A worker wakes a traversal more often than the traversal moves: a notification echoes a wake
that already ran, a timer fires for a pause the traversal has left. Such a wake visits nothing
and opens no span. A wake that visits, fails, or raises opens one, carrying what caused it (the
signals it consumed), who it is for (the user and channel of the conversation that started the
traversal), and the turn it follows.

A wake that stops for a reason that is no fault of the traversal (a lost lease, a busy
traversal, graphs not loaded yet, a write still in flight) is not an error: it opens no span,
and a span already open is closed with `interrupted` metadata.

Implements `wake_loop.WakeWatch`. Tracing observes and never decides: nothing here raises
into the wake (a failure is logged as `tracing.wake_watch_failed`).
"""

from collections.abc import Sequence
from contextlib import ExitStack
from types import TracebackType
from uuid import UUID

from engine.domain.errors import WriteInFlight
from engine.domain.outcome import Completed, TraversalOutcome
from engine.domain.signal import SignalKind, StoredSignal
from engine.domain.traversal import Traversal
from engine.observability.logging import get_logger
from engine.observability.tracing import Attribute, SpanHandle, SpanKind, SpanSpec, Tracer
from engine.persistence.ports.errors import LeaseLost
from engine.runtime.port import ConversationView, TraversalBusy, WakeTrigger

log = get_logger(__name__)

_CAUSE_LIMIT = 5
"""Signals named on one span; a wake that consumed more says how many in `signals`."""
_RELEASE_PREFIX = "release:"
_NOT_FAULTS = (LeaseLost, TraversalBusy, WriteInFlight)
"""How a wake stops without having failed (`DurableGraphRuntime._walk` does not count them
either; `GraphsNotLoaded` is a `TraversalBusy`)."""


class WakeTrace:
    def __init__(self, tracer: Tracer, traversal: Traversal, trigger: WakeTrigger) -> None:
        self._tracer = tracer
        self._traversal = traversal
        self._trigger = trigger
        self._stack = ExitStack()
        self._span: SpanHandle | None = None
        self._user_key: str | None = None
        self._channel: str | None = None
        self._last_turn_id: UUID | None = None
        self._mailbox: dict[UUID, StoredSignal] = {}
        self._consumed: list[StoredSignal] = []
        self._unnamed = 0

    def __enter__(self) -> "WakeTrace":
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the span. A wake that raised before it had work still gets one, so the
        failure is seen, unless what it raised is no fault of the traversal: then no span
        opens, and an open one closes without an error. The exception propagates unchanged."""
        try:
            if isinstance(error, _NOT_FAULTS):
                if self._span is not None:
                    self._span.update(metadata={"interrupted": type(error).__name__})
                self._stack.close()
                return
            if isinstance(error, Exception):
                self.working()
            self._stack.__exit__(kind, error, traceback)
        except Exception:
            log.warning("tracing.wake_watch_failed", step="close", exc_info=True)

    # --- WakeWatch -------------------------------------------------------------------------

    def conversation(self, view: ConversationView) -> None:
        try:
            contact = view.contact
            if contact is not None:
                self._user_key = contact.user_key
                self._channel = contact.channel
            self._last_turn_id = view.last_turn_id
        except Exception:
            log.warning("tracing.wake_watch_failed", step="conversation", exc_info=True)

    def offered(self, mailbox: Sequence[StoredSignal]) -> None:
        try:
            for signal in mailbox:
                self._mailbox[signal.signal_id] = signal
        except Exception:
            log.warning("tracing.wake_watch_failed", step="offered", exc_info=True)

    def working(self) -> None:
        if self._span is not None:
            return
        try:
            self._span = self._stack.enter_context(self._tracer.span(self._spec()))
        except Exception:
            log.warning("tracing.wake_span_failed", exc_info=True)

    def consumed(self, signal_ids: Sequence[UUID]) -> None:
        try:
            for signal_id in signal_ids:
                signal = self._mailbox.get(signal_id)
                if signal is None:
                    self._unnamed += 1
                else:
                    self._consumed.append(signal)
        except Exception:
            log.warning("tracing.wake_watch_failed", step="consumed", exc_info=True)

    # --- the runtime -----------------------------------------------------------------------

    def finish(self, outcome: TraversalOutcome, *, visits: int) -> None:
        """Record how the wake ended. A wake that visited nothing and did not fail leaves no
        span. The wake has already committed: a failure here is logged, never raised."""
        try:
            self._finish(outcome, visits=visits)
        except Exception:
            log.warning("tracing.wake_watch_failed", step="finish", exc_info=True)

    def _finish(self, outcome: TraversalOutcome, *, visits: int) -> None:
        failed = isinstance(outcome, Completed) and outcome.status == "FAILED"
        if failed:
            self.working()
        if self._span is None:
            return
        metadata: dict[str, Attribute] = {
            "outcome": type(outcome).__name__,
            "status": outcome.status if isinstance(outcome, Completed) else None,
            "visits": visits,
            **self._cause(),
        }
        if visits == 0:
            metadata["noop"] = True
        self._span.update(
            metadata=metadata,
            error="TRAVERSAL_FAILED" if failed else None,
            error_detail=outcome.reason if isinstance(outcome, Completed) and failed else None,
            tags=("failed",) if failed else None,
        )

    # --- internals -------------------------------------------------------------------------

    def _spec(self) -> SpanSpec:
        traversal = self._traversal
        trigger = self._trigger
        origin = traversal.origin_conversation_id
        tags = [f"graph:{traversal.graph_id}@{traversal.graph_version}"]
        if self._channel is not None:
            tags.append(f"channel:{self._channel}")
        metadata: dict[str, Attribute] = {
            "traversal_id": str(traversal.id),
            "case_id": str(traversal.case_id),
            "trigger": trigger.value,
        }
        if self._last_turn_id is not None:
            metadata["origin_turn_id"] = str(self._last_turn_id)
        return SpanSpec(
            kind=SpanKind.WAKE,
            name=f"wake:{trigger.value.lower()}",
            trace_key=f"{traversal.id}:{trigger.value}:{traversal.last_visit_seq}",
            origin_trace_key=str(self._last_turn_id) if self._last_turn_id is not None else None,
            # A traversal started outside a conversation is grouped with its case's others.
            session_id=str(origin) if origin is not None else f"case:{traversal.case_id}",
            user_key=self._user_key,
            tags=tuple(tags),
            metadata=metadata,
        )

    def _cause(self) -> dict[str, Attribute]:
        """What the wake consumed: signal kinds, sources and dedupe keys (never a payload),
        and the timer or human task behind them."""
        consumed = self._consumed
        total = len(consumed) + self._unnamed
        if total == 0:
            return {}
        named = consumed[:_CAUSE_LIMIT]
        cause: dict[str, Attribute] = {
            "signals": total,
            "signal_kinds": ",".join(dict.fromkeys(s.signal.kind.value for s in named)),
            "signal_dedupe_keys": ",".join(s.signal.dedupe_key for s in named),
        }
        sources = dict.fromkeys(s.signal.source for s in named if s.signal.source)
        if sources:
            cause["signal_sources"] = ",".join(sources)
        if named:
            cause["signal_id"] = str(named[0].signal_id)
        for stored in named:
            signal = stored.signal
            if signal.kind is SignalKind.TIMER_FIRED and "timer_id" not in cause:
                cause["timer_id"] = _text(signal.payload.get("timer_id"))
                cause["timer_purpose"] = _text(signal.payload.get("purpose"))
            if signal.kind is SignalKind.AGENT_RELEASE and "task_id" not in cause:
                cause["task_id"] = signal.dedupe_key.removeprefix(_RELEASE_PREFIX)
        return cause


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None
