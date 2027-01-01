"""Which traversals a scenario touched, in order: an `OutcomeListener` wrapped around the
engine's own (the conversation layer's composer/outbox listener), so the probe can find every
traversal of the scenario, finished ones included, without a query the engine does not have.
"""

from dataclasses import dataclass, field

from engine.domain.outcome import TraversalOutcome
from engine.domain.traversal import TraversalId
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.port import MessagesEvent, NoOutcomeListener, OutcomeEvent, OutcomeListener


@dataclass
class TraversalTracker:
    """Records the traversal of every outcome event, then hands the event to `inner`."""

    inner: OutcomeListener = field(default_factory=NoOutcomeListener)
    touched: list[TraversalId] = field(default_factory=list)
    """Every traversal with an outcome, most recently touched last (no duplicates)."""
    outcomes: dict[TraversalId, TraversalOutcome] = field(default_factory=dict)
    """The latest outcome of each touched traversal (a preview's `failure`)."""

    async def on_messages(self, uow: UnitOfWork, event: MessagesEvent) -> None:
        await self.inner.on_messages(uow, event)

    async def on_outcome(self, uow: UnitOfWork, event: OutcomeEvent) -> None:
        await self.inner.on_outcome(uow, event)
        if event.traversal_id in self.touched:
            self.touched.remove(event.traversal_id)
        self.touched.append(event.traversal_id)
        self.outcomes[event.traversal_id] = event.outcome

    def reset(self) -> None:
        self.touched.clear()
        self.outcomes.clear()
