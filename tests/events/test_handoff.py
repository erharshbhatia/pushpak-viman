"""`HANDOFF` and human tasks on both backends: the task and package are created
with the checkpoint, the outcome is `Handoff`, release follows `release` once, the SLA timer
follows `sla_breach` and cancels the task, and customer turns reach the task thread."""

from datetime import timedelta
from uuid import UUID

import pytest
from pydantic import ValidationError

from engine.domain.human_task import HumanTask, HumanTaskId, HumanTaskStatus, ReleaseOutcome
from engine.domain.outcome import Handoff
from engine.domain.timer import TimerPurpose
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.graph.spec.nodes.handoff import HandoffSpec
from engine.humans.tasks import TaskRefused
from engine.humans.thread import TaskThread
from engine.humans.views import TaskView
from engine.runtime.port import Started, StartRequest
from tests.events.support import GRAPHS, event_env
from tests.runtime.conftest import HarnessFactory
from tests.runtime.harness import Harness

GRAPH = "handoff_flow@1"


async def _task(harness: Harness, task_id: UUID | None) -> HumanTask:
    assert task_id is not None
    async with harness.container.uow_factory() as uow:
        task = await uow.human_tasks.get(HumanTaskId(task_id))
    assert task is not None
    return task


async def test_handoff_creates_the_task_and_waits_for_a_human(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        turn = harness.turn("Please transfer me.")
        started = await harness.runtime.start_traversal(
            StartRequest(graph=GRAPH, case_id=await harness.open_case(), turn=turn)
        )
        assert isinstance(started, Started)
        outcome = started.outcome
        assert isinstance(outcome, Handoff)
        assert outcome.node_id == "to_agent"
        assert outcome.reason_codes == ("CUSTOMER_REQUEST", "REFUND")
        assert [m.text for m in outcome.messages] == ["Connecting you to a colleague."]
        assert [m.voice_transfer_to for m in outcome.messages] == ["support_line"]
        assert [m.voice_transfer_turn_id for m in outcome.messages] == [turn.id]

        traversal = await harness.traversal(started.traversal_id)
        assert traversal.status is TraversalStatus.WAITING_HUMAN
        task = await _task(harness, outcome.human_task_id)
        assert task.status is HumanTaskStatus.OPEN
        assert (task.queue, task.traversal_id) == ("support", started.traversal_id)
        assert task.sla_due_at == harness.clock.now() + timedelta(minutes=10)
        package = task.package
        assert package["summary"] == "Customer asks about a refund."
        assert package["reason_codes"] == ["CUSTOMER_REQUEST", "REFUND"]
        assert package["problems"] == []
        position = package["position"]
        assert isinstance(position, dict)
        assert position["node_id"] == "to_agent"
        facts = package["facts"]
        assert isinstance(facts, dict)
        assert facts["topic"] == {
            "value": "a refund",
            "source": "COMPUTED",
            "observed_at": harness.clock.now().isoformat(),
            "tool_call_id": None,
            "fresh": True,
        }
        timers = await harness.live_timers(started.traversal_id)
        assert [t.purpose for t in timers] == [TimerPurpose.SLA]
        # Polling again without a signal changes nothing and creates no second task.
        await harness.tick()
        again = await harness.runtime.get(started.traversal_id)
        assert again is not None
        assert again.status is TraversalStatus.WAITING_HUMAN


def test_a_voice_destination_requires_a_customer_message() -> None:
    with pytest.raises(ValidationError, match="voice_transfer_to requires customer_message"):
        HandoffSpec.model_validate(
            {
                "type": "HANDOFF",
                "queue": "support",
                "reason_codes": "['CUSTOMER_REQUEST']",
                "summary": "summary",
                "voice_transfer_to": "support_line",
            }
        )


async def test_release_follows_the_release_edge_once(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        started = await harness.start(GRAPH)
        assert isinstance(started.outcome, Handoff)
        task_id = started.outcome.human_task_id
        assert task_id is not None

        claimed = await env.tasks.claim(task_id, agent="asha")
        assert isinstance(claimed, HumanTask)
        released = await env.tasks.release(
            task_id, ReleaseOutcome(code="RESOLVED", notes="Refund issued", released_by="asha")
        )
        assert isinstance(released, HumanTask)
        assert released.status is HumanTaskStatus.RELEASED
        assert released.outcome == {
            "code": "RESOLVED",
            "notes": "Refund issued",
            "released_by": "asha",
            "details": {},
        }
        twice = await env.tasks.release(task_id, ReleaseOutcome(code="RESOLVED"))
        assert isinstance(twice, TaskRefused)

        await harness.tick()
        traversal = await harness.traversal(started.traversal_id)
        assert (traversal.status, traversal.outcome) == (TraversalStatus.COMPLETED, "RELEASED")
        edges = [(v.node_id, v.edge_label) for v in await harness.visits(started.traversal_id)]
        assert ("to_agent", "release") in edges
        assert ("to_agent", "sla_breach") not in edges
        assert await harness.live_timers(started.traversal_id) == []
        assert (await _task(harness, task_id)).status is HumanTaskStatus.RELEASED


async def test_sla_breach_follows_sla_breach_and_cancels_the_task(
    make_harness: HarnessFactory,
) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        started = await harness.start(GRAPH)
        assert isinstance(started.outcome, Handoff)
        task_id = started.outcome.human_task_id
        assert task_id is not None

        await harness.advance(timedelta(minutes=9))
        assert (await harness.traversal(started.traversal_id)).status is (
            TraversalStatus.WAITING_HUMAN
        )
        await harness.advance(timedelta(minutes=1))
        traversal = await harness.traversal(started.traversal_id)
        assert traversal.outcome == "SLA_BREACHED"
        edges = [(v.node_id, v.edge_label) for v in await harness.visits(started.traversal_id)]
        assert ("to_agent", "sla_breach") in edges
        assert (await _task(harness, task_id)).status is HumanTaskStatus.CANCELLED
        late = await env.tasks.release(task_id, ReleaseOutcome(code="RESOLVED"))
        assert isinstance(late, TaskRefused)


async def test_cancelling_the_traversal_cancels_its_task(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        started = await harness.start(GRAPH)
        assert isinstance(started.outcome, Handoff)
        await harness.runtime.cancel(started.traversal_id, "customer left")
        task = await _task(harness, started.outcome.human_task_id)
        assert task.status is HumanTaskStatus.CANCELLED


async def test_thread_notes_and_task_view(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        started = await harness.start(GRAPH)
        assert isinstance(started.outcome, Handoff)
        task_id = started.outcome.human_task_id
        assert task_id is not None
        thread = TaskThread(clock=harness.clock, ids=harness.ids)
        async with harness.container.uow_factory() as uow:
            relayed = await thread.append_customer_turn(
                uow, traversal_id=started.traversal_id, text="Any news?"
            )
            nobody = await thread.append_customer_turn(
                uow, traversal_id=TraversalId(harness.ids.new()), text="hello"
            )
            await uow.commit()
        assert relayed is not None
        assert nobody is None
        await env.tasks.add_note(task_id, author="asha", body="Looking into it")

        listed = await env.tasks.list_open(queue="support")
        assert [t.task_id for t in listed.items] == [task_id]
        view = await env.tasks.show(task_id)
        assert isinstance(view, TaskView)
        assert [(n.author, n.body) for n in view.notes] == [
            ("customer", "Any news?"),
            ("asha", "Looking into it"),
        ]
        assert view.frames == (
            {"graph_id": "handoff_flow", "graph_version": 1, "cursor": "to_agent"},
        )
        assert view.tool_calls == ()
        assert view.recent_turns == ()
        assert isinstance(await env.tasks.show(harness.ids.new()), TaskRefused)
