"""Which pending signal a pause accepts (the walker decides; the mailbox only stores).

- `EVENT` matches a wait on its `source`; `HINT` a wait listing its source as a hint; when
  both the signal and the wait carry a correlation key the keys must be equal, so a
  late callback or hint for an earlier reference never ends the next wait;
- `TIMER_FIRED` matches only the timer the pause scheduled (by id), so a stale timer signal
  (fired just before the pause ended) never ends a later pause of the same node;
- `AGENT_RELEASE` matches the open human wait of the task it releases, never a wait that
  is only about to open (a stale release cannot end a later handoff).
"""

from collections.abc import Sequence
from uuid import UUID

from engine.domain.signal import SignalKind, StoredSignal
from engine.domain.traversal import OpenWait
from engine.domain.wait import WaitKind
from engine.nodes.results import WaitRequest


def matches_timer(stored: StoredSignal, timer_id: UUID) -> bool:
    signal = stored.signal
    return signal.kind is SignalKind.TIMER_FIRED and signal.payload.get("timer_id") == str(timer_id)


def matches_wait(stored: StoredSignal, wait: OpenWait | None) -> bool:
    if wait is None:
        return False
    if wait.timer_id is not None and matches_timer(stored, wait.timer_id):
        return True
    if stored.signal.kind is SignalKind.AGENT_RELEASE:
        return wait.kind is WaitKind.HUMAN and _releases(stored, wait.human_task_id)
    return _matches_source(stored, wait.kind, wait.event_source, wait.event_key, wait.hint_sources)


def preferred_signal(mailbox: Sequence[StoredSignal], wait: OpenWait) -> StoredSignal | None:
    """The signal a wait takes: the oldest matching one, except that an `AGENT_RELEASE` for
    a human wait beats its SLA timer."""
    matching = [s for s in mailbox if matches_wait(s, wait)]
    released = next((s for s in matching if s.signal.kind is SignalKind.AGENT_RELEASE), None)
    return released or (matching[0] if matching else None)


def matches_request(stored: StoredSignal, request: WaitRequest) -> bool:
    """For a wait about to open (no timer yet): only events can already be waiting."""
    return _matches_source(
        stored, request.kind, request.event_source, request.event_key, request.hint_sources
    )


def _matches_source(
    stored: StoredSignal,
    kind: WaitKind,
    event_source: str | None,
    event_key: str | None,
    hints: tuple[str, ...],
) -> bool:
    if kind is not WaitKind.EVENT:
        return False
    signal = stored.signal
    match signal.kind:
        case SignalKind.EVENT:
            return signal.source == event_source and _same_key(signal.correlation_key, event_key)
        case SignalKind.HINT:
            return signal.source in hints and _same_key(signal.correlation_key, event_key)
        case SignalKind.AGENT_RELEASE | SignalKind.TIMER_FIRED | SignalKind.CANCEL:
            return False


def _same_key(signal_key: str | None, wait_key: str | None) -> bool:
    """Keys must agree when both sides have one; an unkeyed side matches by source alone
    (a wait on a repeating source declares its key, V037)."""
    return signal_key is None or wait_key is None or signal_key == wait_key


def _releases(stored: StoredSignal, task_id: UUID | None) -> bool:
    return task_id is not None and stored.signal.payload.get("task_id") == str(task_id)
