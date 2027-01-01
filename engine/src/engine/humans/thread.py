"""The task thread port for the conversation layer: while a human owns the case, each
customer turn is appended to the active task of the traversal that handed off (safety screening
still runs first).

Runs inside the caller's unit of work (the turn's), so the turn and its thread entry commit
together.
"""

from uuid import UUID

from engine.domain.clock import Clock
from engine.domain.human_task import HumanTaskNote
from engine.domain.ids import IdGenerator
from engine.persistence.ports.uow import UnitOfWork

CUSTOMER_AUTHOR = "customer"


class TaskThread:
    def __init__(self, *, clock: Clock, ids: IdGenerator) -> None:
        self._clock = clock
        self._ids = ids

    async def append_customer_turn(
        self, uow: UnitOfWork, *, traversal_id: UUID, text: str
    ) -> HumanTaskNote | None:
        """Append `text` to the traversal's active task; None when no task is active (the
        agent released it meanwhile: the caller routes the turn to automation instead)."""
        task = await uow.human_tasks.get_active_for_traversal(traversal_id)
        if task is None:
            return None
        note = HumanTaskNote(
            note_id=self._ids.new(),
            tenant_id=task.tenant_id,
            task_id=task.task_id,
            author=CUSTOMER_AUTHOR,
            body=text,
            created_at=self._clock.now(),
        )
        return await uow.human_tasks.add_note(note)
