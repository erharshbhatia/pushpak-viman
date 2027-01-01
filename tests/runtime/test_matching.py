"""A wait with a key takes only the event, or hint, for that key; unkeyed waits and
signals still match by source."""

from datetime import UTC, datetime
from uuid import uuid4

from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.traversal import OpenWait
from engine.domain.wait import WaitKind
from engine.runtime.matching import matches_wait

NOW = datetime(2026, 11, 12, tzinfo=UTC)


def signal(kind: SignalKind, key: str | None, source: str = "payment") -> StoredSignal:
    return StoredSignal(
        signal_id=uuid4(),
        tenant_id="default",
        traversal_id=uuid4(),
        signal=Signal(kind=kind, dedupe_key=f"{source}:{key}", source=source, correlation_key=key),
        received_at=NOW,
    )


def wait(key: str | None) -> OpenWait:
    return OpenWait(
        node_id="await_payment",
        frame_depth=0,
        kind=WaitKind.EVENT,
        opened_visit_seq=3,
        event_source="payment",
        event_key=key,
        hint_sources=("payment_hint",),
    )


def test_event_for_another_key_does_not_match_the_open_wait() -> None:
    stale = signal(SignalKind.EVENT, "ORDER-1")

    assert not matches_wait(stale, wait("ORDER-2"))


def test_hint_for_another_key_does_not_match_the_open_wait() -> None:
    stale = signal(SignalKind.HINT, "ORDER-1", source="payment_hint")

    assert not matches_wait(stale, wait("ORDER-2"))


def test_event_with_the_wait_key_matches() -> None:
    fresh = signal(SignalKind.EVENT, "ORDER-2")

    assert matches_wait(fresh, wait("ORDER-2"))
    assert matches_wait(signal(SignalKind.HINT, "ORDER-2", source="payment_hint"), wait("ORDER-2"))


def test_unkeyed_signal_or_wait_still_matches_by_source() -> None:
    assert matches_wait(signal(SignalKind.EVENT, None), wait("ORDER-2"))
    assert matches_wait(signal(SignalKind.EVENT, "ORDER-1"), wait(None))
    assert not matches_wait(signal(SignalKind.EVENT, "ORDER-2", source="other"), wait("ORDER-2"))
