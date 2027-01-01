"""A message is sent iff the visit that produced it committed: each checkpoint
enqueues its own messages in its unit of work, so a crash or lost lease later in the wake
never loses them, and nothing is enqueued twice."""

from datetime import timedelta

import pytest

from engine.domain.signal import SignalKind
from engine.domain.traversal import TraversalStatus
from engine.graph.spec.nodes.set import SetSpec
from engine.runtime.port import StartRequest
from tests.runtime.conftest import HarnessFactory
from tests.runtime.crash import SimulatedCrash, crashing_registry
from tests.runtime.harness import BEHAVIOURS

LINK = "Pay here: https://pay.example/ref-1"
GRAPH = "pay_link@1"


async def test_messages_of_committed_visits_are_sent_after_a_crash(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(
        graphs_dir=BEHAVIOURS, owner="worker-a", executors=crashing_registry(SetSpec)
    ) as a:
        case = await a.open_case()
        await a.open_conversation(case)
        with pytest.raises(SimulatedCrash):
            await a.runtime.start_traversal(StartRequest(graph=GRAPH, case_id=case))
        crashed = await a.traversal_of(case, "pay_link")
        assert crashed.status is TraversalStatus.RUNNING
    async with make_harness(graphs_dir=BEHAVIOURS, owner="worker-b") as b:
        report = await b.advance(timedelta(seconds=31))
        assert report.recovered == 1
        recovered = await b.traversal(crashed.id)
        assert recovered.status is TraversalStatus.WAITING_EVENT
        assert await b.outbox_texts() == [LINK]
        assert await b.outbox_keys() == [f"{crashed.id}:1:0"]


async def test_recovery_does_not_resend_messages_already_enqueued(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=BEHAVIOURS) as h:
        case = await h.open_case()
        await h.open_conversation(case)
        started = await h.runtime.start_traversal(StartRequest(graph=GRAPH, case_id=case))
        tid = started.traversal_id
        assert await h.outbox_texts() == [LINK]
        # a later sweep, and the same visit's messages offered to the listener again
        # (a replayed checkpoint): still one row.
        await h.advance(timedelta(seconds=31))
        assert h.listener.inner is not None
        async with h.container.uow_factory() as uow:
            await h.listener.inner.on_messages(uow, h.listener.message_events[0])
            await uow.commit()
        assert await h.outbox_texts() == [LINK]
        await h.signal(tid, SignalKind.EVENT, key="paid-1", source="callback", payload={})
        await h.tick()
        assert await h.outbox_texts() == [LINK, "Payment received."]
        keys = await h.outbox_keys()
        assert len(set(keys)) == len(keys)
