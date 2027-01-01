"""The port to a human's task thread (implemented by `engine.humans.thread.TaskThread`).

While a person owns the conversation, customer turns are appended to the active task of the
traversal that handed off.
"""

from typing import Protocol
from uuid import UUID

from engine.persistence.ports.uow import UnitOfWork


class HumanThread(Protocol):
    async def append_customer_turn(
        self, uow: UnitOfWork, *, traversal_id: UUID, text: str
    ) -> object | None:
        """Append the turn to the traversal's active task; None when no task is active (the
        agent released it meanwhile), and the turn then goes to the automation."""
        ...
