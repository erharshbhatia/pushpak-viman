"""Contract suite: `HumanTaskRepository` (both backends): one active task per traversal,
version-checked claim/release, cancel on wait end, queue pages by SLA, SLA-due list, notes."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta

import pytest

from engine.domain.human_task import HumanTask, HumanTaskId, HumanTaskNote, HumanTaskStatus
from engine.domain.traversal import Traversal
from engine.persistence.ports.errors import AlreadyExists, ConcurrencyConflict, NotFound
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, TENANT, new_id, seed_traversal

type Factory = Callable[[], UnitOfWork]


def task(traversal: Traversal, *, queue: str = "q1", sla_minutes: int = 15) -> HumanTask:
    return HumanTask(
        task_id=HumanTaskId(new_id()),
        tenant_id=TENANT,
        case_id=traversal.case_id,
        traversal_id=traversal.id,
        queue=queue,
        status=HumanTaskStatus.OPEN,
        reason_codes=("CUSTOMER_REQUEST",),
        package={"summary": "needs a person", "facts": {"x": {"value": 1}}},
        sla_due_at=AT + timedelta(minutes=sla_minutes),
        version=1,
        created_at=AT,
    )


def note(t: HumanTask, body: str, *, seconds: int = 0) -> HumanTaskNote:
    return HumanTaskNote(
        note_id=new_id(),
        tenant_id=TENANT,
        task_id=t.task_id,
        author="agent-1",
        body=body,
        created_at=AT + timedelta(seconds=seconds),
    )


async def test_create_get_and_one_active_task_per_traversal(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        created = await uow.human_tasks.create(task(seeded))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.human_tasks.get(created.task_id) == created
        assert await uow.human_tasks.get_active_for_traversal(seeded.id) == created
        assert await uow.human_tasks.get(HumanTaskId(new_id())) is None
    async with uow_factory() as uow:
        with pytest.raises(AlreadyExists):
            await uow.human_tasks.create(task(seeded))
    async with uow_factory() as uow:
        with pytest.raises(AlreadyExists):
            await uow.human_tasks.create(created)


async def test_claim_and_release_are_version_checked(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        created = await uow.human_tasks.create(task(seeded))
        await uow.commit()
    async with uow_factory() as uow:
        claimed = await uow.human_tasks.claim(
            created.task_id, agent="agent-1", expected_version=1, now=AT
        )
        await uow.commit()
    assert claimed == replace(
        created, status=HumanTaskStatus.CLAIMED, assignee="agent-1", claimed_at=AT, version=2
    )
    async with uow_factory() as uow:
        with pytest.raises(ConcurrencyConflict):
            await uow.human_tasks.release(
                created.task_id, outcome={"code": "DONE"}, expected_version=1, now=AT
            )
    async with uow_factory() as uow:
        released = await uow.human_tasks.release(
            created.task_id, outcome={"code": "DONE"}, expected_version=2, now=AT
        )
        await uow.commit()
    assert released.status is HumanTaskStatus.RELEASED
    assert released.outcome == {"code": "DONE"}
    assert (released.released_at, released.version) == (AT, 3)
    async with uow_factory() as uow:
        assert await uow.human_tasks.get_active_for_traversal(seeded.id) is None
        with pytest.raises(ConcurrencyConflict):
            await uow.human_tasks.claim(created.task_id, agent="x", expected_version=3, now=AT)
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.human_tasks.claim(
                HumanTaskId(new_id()), agent="x", expected_version=1, now=AT
            )


async def test_cancel_active_ends_the_task_and_allows_a_new_one(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        assert await uow.human_tasks.cancel_active(seeded.id, now=AT) is None
        created = await uow.human_tasks.create(task(seeded))
        await uow.commit()
    async with uow_factory() as uow:
        cancelled = await uow.human_tasks.cancel_active(seeded.id, now=AT)
        await uow.commit()
    assert cancelled == replace(created, status=HumanTaskStatus.CANCELLED, version=2)
    async with uow_factory() as uow:
        again = await uow.human_tasks.create(task(seeded))
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.human_tasks.get_active_for_traversal(seeded.id) == again


async def test_list_open_pages_by_sla_and_filters_queue(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        tasks = []
        for minutes, queue in ((30, "q1"), (10, "q2"), (20, "q1")):
            seeded = await seed_traversal(uow)
            tasks.append(
                await uow.human_tasks.create(task(seeded, queue=queue, sla_minutes=minutes))
            )
        await uow.commit()
    by_sla = sorted(tasks, key=lambda t: t.sla_due_at)
    async with uow_factory() as uow:
        first = await uow.human_tasks.list_open(TENANT, queue=None, limit=2)
        assert first.items == tuple(by_sla[:2])
        assert first.next_cursor is not None
        second = await uow.human_tasks.list_open(
            TENANT, queue=None, limit=2, after=first.next_cursor
        )
        assert second.items == (by_sla[2],)
        assert second.next_cursor is None
        q1 = await uow.human_tasks.list_open(TENANT, queue="q1", limit=10)
        assert [t.queue for t in q1.items] == ["q1", "q1"]
        assert (await uow.human_tasks.list_open("other", queue=None, limit=10)).items == ()
        due = await uow.human_tasks.list_sla_due(now=AT + timedelta(minutes=20), limit=10)
        assert due == by_sla[:2]


async def test_notes_are_appended_in_order(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        seeded = await seed_traversal(uow)
        created = await uow.human_tasks.create(task(seeded))
        second, first = note(created, "second", seconds=5), note(created, "first", seconds=1)
        await uow.human_tasks.add_note(second)
        await uow.human_tasks.add_note(first)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.human_tasks.list_notes(created.task_id, limit=10) == [first, second]
        assert await uow.human_tasks.list_notes(created.task_id, limit=1) == [first]
        with pytest.raises(NotFound):
            await uow.human_tasks.add_note(
                replace(first, note_id=new_id(), task_id=HumanTaskId(new_id()))
            )
