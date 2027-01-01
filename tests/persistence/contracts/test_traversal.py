"""Contract suite: `TraversalRepository` (both backends): leases, fencing, open-per-case."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage, SlotSchema
from engine.domain.traversal import (
    Frame,
    OpenWait,
    PendingPrompt,
    SubgraphReturn,
    TraversalId,
    TraversalStatus,
)
from engine.domain.turn import Attachment, Turn, TurnId
from engine.domain.wait import WaitKind
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import (
    AT,
    DECIMAL,
    LEASE,
    OWNER,
    fact,
    finished,
    new_id,
    seed_graph_and_case,
    seed_traversal,
    traversal,
)

type Factory = Callable[[], UnitOfWork]
LATER = AT + timedelta(minutes=5)


async def test_create_then_get_round_trips(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        stored_case = await seed_graph_and_case(uow)
        built = traversal(stored_case.case_id)
        assert await uow.traversals.create(built) == Created(built)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversals.get(built.id) == built


async def test_frame_state_round_trips_with_exact_value_types(uow_factory: Factory) -> None:
    question = NeedInput(
        node_id="pick",
        node_type="CHOOSE",
        prompt=RenderedMessage(response_id="pick", text="Pick one"),
        slot=SlotSchema(name="choice", type="string", pattern="\\d+"),
        options=(ChoiceOption(id="a", label="A"),),
        attempt=2,
        expires_at=AT + timedelta(hours=24),
    )
    measured = Fact(
        value={"amount": DECIMAL, "due": AT, "wait": timedelta(minutes=16), "tags": ["x", 1]},
        provenance=Provenance(
            source=FactSource.ENTERPRISE,
            observed_at=AT,
            tool_call_id=new_id(),
            max_age=timedelta(seconds=60),
            realtime=True,
        ),
    )
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        rich = replace(
            seeded,
            status=TraversalStatus.AWAITING_INPUT,
            frames=(
                Frame(
                    graph_id="survey",
                    graph_version=1,
                    cursor="call_sub",
                    ctx={"measured": measured, "flag": fact(True)},
                    attempts={"ask": 2},
                    returned=SubgraphReturn(outcome="DONE", output={"score": fact(5)}),
                ),
                Frame(
                    graph_id="rating",
                    graph_version=3,
                    cursor="pick",
                    inputs={"topic": fact("x", FactSource.CUSTOMER)},
                ),
            ),
            wait=OpenWait(
                node_id="await",
                frame_depth=0,
                kind=WaitKind.EVENT,
                opened_visit_seq=4,
                event_source="source_a",
                event_key="ref-1",
                hint_sources=("hint_a",),
                deadline_at=AT + timedelta(minutes=16),
                timer_id=new_id(),
            ),
            prompt=PendingPrompt(
                node_id="pick",
                frame_depth=1,
                question=question,
                timer_id=new_id(),
                state={"options": [{"id": "a"}]},
                asked_at=AT + timedelta(minutes=1),
            ),
            active_turn=Turn(
                id=TurnId(new_id()),
                text="two",
                attachments=(Attachment(media_type="image/png", sha256="ab", size_bytes=3),),
            ),
            last_input_turn_id=TurnId(new_id()),
            last_visit_seq=7,
            updated_at=LATER,
        )
        await uow.traversals.save_checkpoint(
            rich, expected_version=1, owner=OWNER, lease_until=LATER
        )
        await uow.commit()
    async with uow_factory() as uow:
        loaded = await uow.traversals.get(seeded.id)
    assert loaded == replace(rich, version=2, lease_expires_at=LATER)


async def test_carried_provenance_round_trips(uow_factory: Factory) -> None:
    """A start input keeps where it was carried from, and whether a question
    used it, in the frame stack."""
    carried = Fact(
        value="A-1",
        provenance=Provenance(
            source=FactSource.CUSTOMER,
            observed_at=AT,
            max_age=timedelta(hours=1),
            carried=Carried(origin=CarriedFrom.READING, ref="turn-1", used=True),
        ),
    )
    offered = Fact(
        value=3,
        provenance=Provenance(
            source=FactSource.COMPUTED,
            observed_at=AT,
            carried=Carried(origin=CarriedFrom.CUSTOMER_CONFIRMATION),
        ),
    )
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        top = replace(seeded.frames[0], ctx={"ref": carried, "n": offered, "plain": fact(1)})
        updated = replace(seeded, frames=(top,), updated_at=LATER)
        await uow.traversals.save_checkpoint(
            updated, expected_version=1, owner=OWNER, lease_until=LATER
        )
        await uow.commit()
    async with uow_factory() as uow:
        loaded = await uow.traversals.get(seeded.id)
    assert loaded is not None
    assert loaded.frames[0].ctx == top.ctx


async def test_second_open_traversal_of_a_graph_for_a_case_returns_existing(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        stored_case = await seed_graph_and_case(uow)
        first = traversal(stored_case.case_id)
        await uow.traversals.create(first)
        await uow.commit()
    async with uow_factory() as uow:
        result = await uow.traversals.create(traversal(stored_case.case_id))
        assert result == Existing(first)
        await uow.traversals.save_checkpoint(
            finished(first), expected_version=1, owner=OWNER, lease_until=LATER
        )
        await uow.commit()
    async with uow_factory() as uow:
        again = traversal(stored_case.case_id)
        assert await uow.traversals.create(again) == Created(again)


async def test_find_open_and_list_open_for_cases(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        case_a = await seed_graph_and_case(uow)
        case_b = await seed_graph_and_case(uow)
        open_a = traversal(case_a.case_id)
        done_b = traversal(case_b.case_id, status=TraversalStatus.COMPLETED)
        for built in (open_a, done_b):
            await uow.traversals.create(built)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversals.find_open(case_a.case_id, "survey") == open_a
        assert await uow.traversals.find_open(case_b.case_id, "survey") is None
        assert await uow.traversals.find_open(case_a.case_id, "other") is None
        both = [case_a.case_id, case_b.case_id]
        assert await uow.traversals.list_open_for_cases(both, limit=10) == [open_a]
        assert await uow.traversals.list_open_for_cases(both, limit=0) == []
        assert await uow.traversals.list_open_for_cases([], limit=10) == []


async def test_list_for_cases_returns_open_and_ended_runs_newest_first(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        case_a = await seed_graph_and_case(uow)
        case_b = await seed_graph_and_case(uow)
        other = await seed_graph_and_case(uow)
        oldest = traversal(case_a.case_id, status=TraversalStatus.FAILED)
        middle = replace(
            traversal(case_b.case_id, status=TraversalStatus.COMPLETED),
            created_at=AT + timedelta(minutes=1),
        )
        newest = replace(traversal(case_a.case_id), created_at=AT + timedelta(minutes=2))
        for built in (oldest, middle, newest, traversal(other.case_id)):
            await uow.traversals.create(built)
        await uow.commit()
    async with uow_factory() as uow:
        both = [case_a.case_id, case_b.case_id]
        assert await uow.traversals.list_for_cases(both, limit=10) == [newest, middle, oldest]
        assert await uow.traversals.list_for_cases(both, limit=1) == [newest]
        assert await uow.traversals.list_for_cases([], limit=10) == []


async def test_acquire_lease_rules(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        free = await seed_traversal(uow, owner=None)
        await uow.commit()
    async with uow_factory() as uow:
        taken = await uow.traversals.acquire_lease(free.id, owner="a", until=AT + LEASE, now=AT)
        assert taken is not None
        assert (taken.lease_owner, taken.lease_expires_at, taken.version) == ("a", AT + LEASE, 1)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversals.acquire_lease(free.id, owner="b", until=LATER, now=AT) is None
        again = await uow.traversals.acquire_lease(free.id, owner="a", until=LATER, now=AT)
        assert again is not None
        assert again.lease_expires_at == LATER
        after_expiry = LATER + timedelta(seconds=1)
        stolen = await uow.traversals.acquire_lease(
            free.id, owner="b", until=after_expiry + LEASE, now=after_expiry
        )
        assert stolen is not None
        assert stolen.lease_owner == "b"


async def test_acquire_lease_of_unknown_traversal_raises(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.traversals.acquire_lease(
                TraversalId(new_id()), owner="a", until=LATER, now=AT
            )


async def test_two_concurrent_acquirers_one_wins(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        free = await seed_traversal(uow, owner=None)
        await uow.commit()
    async with uow_factory() as first, uow_factory() as second:
        won = await first.traversals.acquire_lease(free.id, owner="a", until=LATER, now=AT)
        # Postgres blocks the second UPDATE on the row lock until the first commits.
        racing = asyncio.create_task(
            second.traversals.acquire_lease(free.id, owner="b", until=LATER, now=AT)
        )
        await asyncio.sleep(0.2)
        await first.commit()
        lost = await racing
        await second.commit()
    assert won is not None
    assert won.lease_owner == "a"
    assert lost is None
    async with uow_factory() as uow:
        stored = await uow.traversals.get(free.id)
    assert stored is not None
    assert stored.lease_owner == "a"


async def test_save_checkpoint_fences_on_owner_and_version(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.commit()
    moved = replace(seeded, updated_at=LATER, last_visit_seq=1)
    async with uow_factory() as uow:
        saved = await uow.traversals.save_checkpoint(
            moved, expected_version=1, owner=OWNER, lease_until=LATER
        )
        await uow.commit()
    assert (saved.version, saved.lease_expires_at, saved.last_visit_seq) == (2, LATER, 1)
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.traversals.save_checkpoint(
                moved, expected_version=1, owner=OWNER, lease_until=LATER
            )
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.traversals.save_checkpoint(
                moved, expected_version=2, owner="intruder", lease_until=LATER
            )


async def test_expired_lease_taken_by_another_worker_fences_the_old_holder(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.commit()
    expired = AT + LEASE + timedelta(seconds=1)
    async with uow_factory() as uow:
        taken = await uow.traversals.acquire_lease(
            seeded.id, owner="b", until=expired + LEASE, now=expired
        )
        assert taken is not None
        await uow.commit()
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.traversals.save_checkpoint(
                seeded, expected_version=1, owner=OWNER, lease_until=LATER
            )
        with pytest.raises(LeaseLost):
            await uow.traversals.extend_lease(seeded.id, owner=OWNER, until=LATER)


async def test_extend_and_release_lease(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.traversals.extend_lease(seeded.id, owner=OWNER, until=LATER)
        await uow.commit()
    async with uow_factory() as uow:
        stored = await uow.traversals.get(seeded.id)
        assert stored is not None
        assert stored.lease_expires_at == LATER
        with pytest.raises(LeaseLost):
            await uow.traversals.release_lease(seeded.id, owner=OWNER, expected_version=5)
    async with uow_factory() as uow:
        released = await uow.traversals.release_lease(seeded.id, owner=OWNER, expected_version=1)
        await uow.commit()
    assert (released.lease_owner, released.lease_expires_at, released.version) == (None, None, 1)


async def test_list_expired_walking_finds_running_traversals_with_expired_leases(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        running = await seed_traversal(uow)
        stored_case = await seed_graph_and_case(uow)
        paused = traversal(stored_case.case_id, status=TraversalStatus.AWAITING_INPUT, owner=None)
        await uow.traversals.create(paused)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversals.list_expired_walking(now=AT, limit=10) == []
        later = AT + LEASE + timedelta(seconds=1)
        expired = await uow.traversals.list_expired_walking(now=later, limit=10)
        assert [t.id for t in expired] == [running.id]
        assert await uow.traversals.list_expired_walking(now=later, limit=0) == []


async def test_count_open_pinned_counts_root_and_subgraph_frame_pins_once(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        root = traversal((await seed_graph_and_case(uow)).case_id)
        sub_frame = Frame(graph_id="helper", graph_version=2, cursor="ask")
        calling = replace(
            traversal((await seed_graph_and_case(uow)).case_id),
            frames=(*root.frames, sub_frame),
        )
        done = finished(
            replace(traversal((await seed_graph_and_case(uow)).case_id), frames=calling.frames)
        )
        for built in (root, calling, done):
            await uow.traversals.create(built)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversals.count_open_pinned("t1", "survey", 1) == 2
        assert await uow.traversals.count_open_pinned("t1", "helper", 2) == 1
        assert await uow.traversals.count_open_pinned("t1", "helper", 1) == 0
        assert await uow.traversals.count_open_pinned("other-tenant", "survey", 1) == 0


async def test_count_open_pinned_needs_graph_and_version_in_the_same_frame(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        root = traversal((await seed_graph_and_case(uow)).case_id)
        # "helper" appears at version 1 and version 2 appears for "other": no frame is helper@2.
        frames = (
            *root.frames,
            Frame(graph_id="helper", graph_version=1, cursor="ask"),
            Frame(graph_id="other", graph_version=2, cursor="ask"),
        )
        await uow.traversals.create(replace(root, frames=frames))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.traversals.count_open_pinned("t1", "helper", 2) == 0
        assert await uow.traversals.count_open_pinned("t1", "helper", 1) == 1
        assert await uow.traversals.count_open_pinned("t1", "other", 2) == 1


async def test_wake_failures_count_under_the_lease_and_reset_on_checkpoint(
    uow_factory: Factory,
) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        await uow.commit()
    assert seeded.wake_failures == 0
    async with uow_factory() as uow:
        assert await uow.traversals.record_wake_failure(seeded.id, owner=OWNER) == 1
        assert await uow.traversals.record_wake_failure(seeded.id, owner=OWNER) == 2
        with pytest.raises(LeaseLost):
            await uow.traversals.record_wake_failure(seeded.id, owner="intruder")
        await uow.commit()
    async with uow_factory() as uow:
        stored = await uow.traversals.get(seeded.id)
        assert stored is not None
        assert (stored.wake_failures, stored.version) == (2, 1)  # counting is not a checkpoint
    async with uow_factory() as uow:
        saved = await uow.traversals.save_checkpoint(
            replace(seeded, updated_at=LATER), expected_version=1, owner=OWNER, lease_until=LATER
        )
        await uow.commit()
    assert saved.wake_failures == 0
    async with uow_factory() as uow:
        stored = await uow.traversals.get(seeded.id)
        assert stored is not None
        assert stored.wake_failures == 0
