"""Human task use cases: list, show, claim, note, release (an agent console and
`rengine task` call these).

Release is one unit of work: the task becomes `RELEASED` (version-checked) and the traversal
gets an `AGENT_RELEASE` signal (dedupe `release:<task_id>`, payload = the outcome), so the
traversal follows its `HANDOFF` node's `release` edge exactly once; workers are notified after
the commit. Refusals are values (unknown task, task no longer active, stale version).
"""

from dataclasses import dataclass
from uuid import UUID

from engine.domain.clock import Clock
from engine.domain.human_task import (
    HumanTask,
    HumanTaskId,
    HumanTaskNote,
    ReleaseOutcome,
)
from engine.domain.ids import IdGenerator
from engine.domain.signal import Signal, SignalKind, StoredSignal
from engine.domain.traversal import TraversalId
from engine.expr.unknown import Value
from engine.humans.views import TaskView, load_task_view
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.notifier import WakeupNotifier
from engine.persistence.ports.results import Cursor, Page
from engine.persistence.ports.uow import UnitOfWorkFactory

log = get_logger(__name__)

RELEASE_SOURCE = "human_task"


@dataclass(frozen=True, slots=True)
class TaskRefused:
    """The task cannot take this action: unknown, no longer active, or changed meanwhile."""

    reason: str


class HumanTasks:
    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        notifier: WakeupNotifier,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._notifier = notifier
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id

    async def list_open(
        self, *, queue: str | None = None, limit: int = 50, after: Cursor | None = None
    ) -> Page[HumanTask]:
        async with self._uow_factory() as uow:
            return await uow.human_tasks.list_open(
                self._tenant_id, queue=queue, limit=limit, after=after
            )

    async def show(self, task_id: UUID) -> TaskView | TaskRefused:
        async with self._uow_factory() as uow:
            task = await uow.human_tasks.get(HumanTaskId(task_id))
            if task is None:
                return TaskRefused(f"task {task_id} does not exist")
            return await load_task_view(uow, task)

    async def claim(self, task_id: UUID, *, agent: str) -> HumanTask | TaskRefused:
        async with self._uow_factory() as uow:
            task = await uow.human_tasks.get(HumanTaskId(task_id))
            if task is None:
                return TaskRefused(f"task {task_id} does not exist")
            try:
                claimed = await uow.human_tasks.claim(
                    task.task_id, agent=agent, expected_version=task.version, now=self._clock.now()
                )
            except ConcurrencyConflict as error:
                return TaskRefused(str(error))
            await uow.commit()
        log.info("human_task.claimed", task_id=str(task_id), traversal_id=str(task.traversal_id))
        return claimed

    async def add_note(
        self, task_id: UUID, *, author: str, body: str
    ) -> HumanTaskNote | TaskRefused:
        async with self._uow_factory() as uow:
            task = await uow.human_tasks.get(HumanTaskId(task_id))
            if task is None:
                return TaskRefused(f"task {task_id} does not exist")
            note = await uow.human_tasks.add_note(self._note(task, author=author, body=body))
            await uow.commit()
        return note

    async def release(self, task_id: UUID, outcome: ReleaseOutcome) -> HumanTask | TaskRefused:
        async with self._uow_factory() as uow:
            task = await uow.human_tasks.get(HumanTaskId(task_id))
            if task is None:
                return TaskRefused(f"task {task_id} does not exist")
            now = self._clock.now()
            if now >= task.sla_due_at:
                # The SLA timer fires at `sla_due_at` and takes `sla_breach`; a late release
                # would claim a handback the traversal never follows.
                return TaskRefused(f"task {task_id} passed its SLA at {task.sla_due_at}")
            try:
                released = await uow.human_tasks.release(
                    task.task_id,
                    outcome=outcome.as_json(),
                    expected_version=task.version,
                    now=now,
                )
            except ConcurrencyConflict as error:
                return TaskRefused(str(error))
            if outcome.notes:
                await uow.human_tasks.add_note(
                    self._note(task, author=outcome.released_by, body=outcome.notes)
                )
            await uow.signals.store(self._release_signal(released, outcome))
            await uow.commit()
        await self._notifier.notify(TraversalId(released.traversal_id))
        log.info(
            "human_task.released",
            task_id=str(task_id),
            traversal_id=str(released.traversal_id),
            outcome=outcome.code,
        )
        return released

    def _note(self, task: HumanTask, *, author: str, body: str) -> HumanTaskNote:
        return HumanTaskNote(
            note_id=self._ids.new(),
            tenant_id=task.tenant_id,
            task_id=task.task_id,
            author=author,
            body=body,
            created_at=self._clock.now(),
        )

    def _release_signal(self, task: HumanTask, outcome: ReleaseOutcome) -> StoredSignal:
        payload: dict[str, Value] = {
            "task_id": str(task.task_id),
            "outcome": outcome.code,
            "released_by": outcome.released_by,
        }
        if outcome.notes:
            payload["notes"] = outcome.notes
        return StoredSignal(
            signal_id=self._ids.new(),
            tenant_id=task.tenant_id,
            traversal_id=task.traversal_id,
            signal=Signal(
                kind=SignalKind.AGENT_RELEASE,
                dedupe_key=f"release:{task.task_id}",
                source=RELEASE_SOURCE,
                payload=payload,
            ),
            received_at=self._clock.now(),
        )
