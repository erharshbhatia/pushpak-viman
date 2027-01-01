"""A human wait takes its task's release over a simultaneous SLA timer."""

from datetime import UTC, datetime
from uuid import uuid4

from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.traversal import OpenWait
from engine.domain.wait import WaitKind
from engine.runtime.matching import preferred_signal

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)


def _stored(kind: SignalKind, key: str, payload: dict[str, str]) -> StoredSignal:
    return StoredSignal(
        signal_id=uuid4(),
        tenant_id="t",
        traversal_id=uuid4(),
        signal=Signal(kind=kind, dedupe_key=key, payload=payload),
        received_at=AT,
    )


def test_release_beats_an_older_sla_timer_and_other_tasks_never_match() -> None:
    task_id, timer_id = uuid4(), uuid4()
    wait = OpenWait(
        node_id="to_agent",
        frame_depth=0,
        kind=WaitKind.HUMAN,
        opened_visit_seq=1,
        timer_id=timer_id,
        human_task_id=task_id,
    )
    timer = _stored(SignalKind.TIMER_FIRED, "timer", {"timer_id": str(timer_id)})
    stale = _stored(SignalKind.AGENT_RELEASE, "release:old", {"task_id": str(uuid4())})
    release = _stored(SignalKind.AGENT_RELEASE, "release:new", {"task_id": str(task_id)})
    assert preferred_signal([timer, stale, release], wait) is release
    assert preferred_signal([timer, stale], wait) is timer
    assert preferred_signal([stale], wait) is None
