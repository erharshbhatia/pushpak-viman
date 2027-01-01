"""Event intake on both backends: signatures, dedupe, early callbacks
delivered on correlation registration (the race), hints vs the authoritative
event, and the unmatched TTL."""

from dataclasses import replace
from datetime import timedelta

from engine.bootstrap import build_event_intake
from engine.domain.inbox import InboxStatus
from engine.domain.outcome import Completed, Waiting
from engine.domain.signal import SignalKind
from engine.domain.traversal import TraversalStatus
from engine.events.intake import EventAccepted, EventRejected
from engine.events.reconciliation import InboxReconciler
from engine.observability.tracing import SpanKind
from tests.events.support import (
    AUTHORITATIVE,
    GRAPHS,
    HINT,
    HINT_SECRET,
    callback_body,
    event_env,
    hint_body,
    order_sources,
    signed,
)
from tests.runtime.conftest import HarnessFactory
from tests.runtime.test_tracing_spans import Opened, RecordingTracer

GRAPH = "order_wait@1"


async def test_bad_signature_is_rejected_and_nothing_is_stored(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        body = callback_body()
        forged = {"X-Signature-256": "sha256=" + "0" * 64}
        for headers in (forged, {}, signed(body, HINT_SECRET)):
            result = await env.intake.receive(AUTHORITATIVE, body, headers)
            assert result == EventRejected(status_code=401, reason="invalid signature")
        async with harness.container.uow_factory() as uow:
            stored = await uow.event_inbox.list_unmatched_by_key(
                "default", source=AUTHORITATIVE, correlation_key="ref-1", limit=10
            )
        assert stored == []


async def test_unknown_source_and_malformed_body_are_rejected(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        body = callback_body()
        unknown = await env.intake.receive("nobody", body, signed(body))
        assert isinstance(unknown, EventRejected)
        assert unknown.status_code == 404
        bad = b'{"event_id": "x", "reference_id": "ref-1", "status": "MAYBE"}'
        malformed = await env.intake.receive(AUTHORITATIVE, bad, signed(bad))
        assert isinstance(malformed, EventRejected)
        assert malformed.status_code == 400


async def test_callback_before_the_wait_is_delivered_when_the_correlation_is_registered(
    make_harness: HarnessFactory,
) -> None:
    """The race: the provider's callback beats the ACT node's correlation registration."""
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        body = callback_body()
        early = await env.intake.receive(AUTHORITATIVE, body, signed(body))
        assert isinstance(early, EventAccepted)
        assert (early.status, early.traversal_id) == (InboxStatus.UNMATCHED, None)

        started = await harness.start(GRAPH)
        assert isinstance(started.outcome, Waiting)
        registered = await env.register(started.traversal_id)
        assert registered.created

        await harness.tick()
        traversal = await harness.traversal(started.traversal_id)
        assert traversal.status is TraversalStatus.COMPLETED
        assert traversal.outcome == "RECEIVED"
        assert traversal.frames[0].ctx["callback"].value == {
            "event_id": "ref-1-PAID",
            "reference_id": "ref-1",
            "status": "PAID",
        }
        async with harness.container.uow_factory() as uow:
            inbox = await uow.event_inbox.get(early.inbox_id)
        assert inbox is not None
        assert (inbox.status, inbox.traversal_id) == (InboxStatus.MATCHED, started.traversal_id)


async def test_duplicate_callback_signals_once(make_harness: HarnessFactory) -> None:
    """The provider retries the same callback; the traversal sees one signal."""
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        started = await harness.start(GRAPH)
        await env.register(started.traversal_id)
        body = callback_body()
        first = await env.intake.receive(AUTHORITATIVE, body, signed(body))
        again = await env.intake.receive(AUTHORITATIVE, body, signed(body))
        assert isinstance(first, EventAccepted)
        assert isinstance(again, EventAccepted)
        assert (first.status, first.duplicate) == (InboxStatus.MATCHED, False)
        assert (again.inbox_id, again.duplicate) == (first.inbox_id, True)
        pending = await harness.pending_signals(started.traversal_id)
        assert [s.signal.dedupe_key for s in pending] == [f"{AUTHORITATIVE}:ref-1-PAID"]
        await harness.tick()
        traversal = await harness.traversal(started.traversal_id)
        assert traversal.outcome == "RECEIVED"


async def test_hint_follows_the_hint_edge_and_the_wait_stays_open(
    make_harness: HarnessFactory,
) -> None:
    """A hint never completes the wait; the authoritative callback still does."""
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        started = await harness.start(GRAPH)
        await env.register(started.traversal_id)
        hint = hint_body()
        noticed = await env.intake.receive(HINT, hint, signed(hint, HINT_SECRET))
        assert isinstance(noticed, EventAccepted)
        assert noticed.traversal_id == started.traversal_id
        pending = await harness.pending_signals(started.traversal_id)
        assert [s.signal.kind for s in pending] == [SignalKind.HINT]

        await harness.tick()
        waiting = await harness.traversal(started.traversal_id)
        assert waiting.status is TraversalStatus.WAITING_EVENT
        edges = [(v.node_id, v.edge_label) for v in await harness.visits(started.traversal_id)]
        assert ("await_callback", "hint.order_hint") in edges
        assert ("await_callback", "next") not in edges

        body = callback_body()
        await env.intake.receive(AUTHORITATIVE, body, signed(body))
        await harness.tick()
        done = await harness.traversal(started.traversal_id)
        assert done.outcome == "RECEIVED"
        final = [(v.node_id, v.edge_label) for v in await harness.visits(started.traversal_id)]
        hinted = final.index(("await_callback", "hint.order_hint"))
        assert hinted < final.index(("await_callback", "next"))


async def test_unmatched_event_past_its_ttl_is_expired_not_delivered(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        body = callback_body()
        early = await env.intake.receive(AUTHORITATIVE, body, signed(body))
        assert isinstance(early, EventAccepted)
        harness.clock.advance(timedelta(hours=24))
        started = await harness.start(GRAPH)
        await env.register(started.traversal_id)
        assert await harness.pending_signals(started.traversal_id) == []

        reconciler = InboxReconciler(
            uow_factory=harness.container.uow_factory, clock=harness.clock, batch_size=10
        )
        assert await reconciler.expire_due() == 1
        expired = await reconciler.list_expired("default", limit=10)
        assert [e.inbox_id for e in expired] == [early.inbox_id]
        traversal = await harness.traversal(started.traversal_id)
        assert traversal.status is TraversalStatus.WAITING_EVENT
        assert not isinstance(started.outcome, Completed)


def _webhook(record: Opened) -> dict[str, object]:
    (update,) = record.handle.updates
    return {**record.spec.metadata, **update["metadata"], "tags": update.get("tags")}  # type: ignore[dict-item]


async def test_a_signed_webhook_is_one_root_span_that_says_what_was_decided_and_never_the_body(
    make_harness: HarnessFactory,
) -> None:
    tracer = RecordingTracer()
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        intake = build_event_intake(replace(harness.container, tracer=tracer), order_sources())
        early = callback_body(event_id="early-1", ref="ref-9")
        await intake.receive(AUTHORITATIVE, early, signed(early))
        started = await harness.start(GRAPH)
        await env.register(started.traversal_id)
        body = callback_body()
        await intake.receive(AUTHORITATIVE, body, signed(body))
        await intake.receive(AUTHORITATIVE, body, signed(body))
        bad = b'{"event_id": "x", "reference_id": "ref-1", "status": "MAYBE"}'
        await intake.receive(AUTHORITATIVE, bad, signed(bad))

    spans = tracer.of(SpanKind.INTAKE)
    assert [span.spec.name for span in spans] == ["webhook"] * 4
    assert all(span.open_stack == () and span.spec.input is None for span in spans)
    unmatched, matched, duplicate, malformed = (_webhook(s) for s in spans)

    assert unmatched["result"] == "unmatched"
    assert unmatched["traversal_id"] is None
    assert unmatched["dedupe_key"] == f"{AUTHORITATIVE}:early-1"
    assert matched["result"] == "matched"
    assert matched["source"] == AUTHORITATIVE
    assert matched["dedupe_key"] == f"{AUTHORITATIVE}:ref-1-PAID"
    assert matched["traversal_id"] == str(started.traversal_id)
    assert spans[1].spec.tags == ("intake:webhook", f"source:{AUTHORITATIVE}")
    assert matched["tags"] == ("webhook:matched",)
    assert duplicate["result"] == "duplicate"
    assert duplicate["inbox_id"] == matched["inbox_id"]
    assert "error" not in spans[1].handle.updates[0]

    assert (malformed["result"], malformed["status_code"]) == ("rejected", 400)
    assert spans[3].handle.updates[0]["error"] == "INVALID_BODY"
    assert "MAYBE" not in str(spans[3].handle.updates[0]), "the body is never quoted"


async def test_a_request_that_is_not_authenticated_leaves_no_span(
    make_harness: HarnessFactory,
) -> None:
    """Anybody can reach the URL: an unknown source or a bad signature is refused and logged,
    and writes nothing to the tracing backend."""
    tracer = RecordingTracer()
    async with make_harness(graphs_dir=GRAPHS) as harness:
        intake = build_event_intake(replace(harness.container, tracer=tracer), order_sources())
        body = callback_body()
        unsigned = await intake.receive(AUTHORITATIVE, body, {})
        forged = await intake.receive(AUTHORITATIVE, body, {"X-Signature": "sha256=00"})
        unknown = await intake.receive("nobody" * 200, body, signed(body))

    assert tracer.opened == []
    assert unsigned == EventRejected(status_code=401, reason="invalid signature")
    assert forged == EventRejected(status_code=401, reason="invalid signature")
    assert isinstance(unknown, EventRejected)
    assert unknown.status_code == 404
    assert len(unknown.reason) < 100, "the name from the URL is cut before it is echoed"
