"""`TurnResultRepository` (`turn_result`): saved outcomes make `deliver_turn` idempotent."""

from typing import Protocol

from engine.domain.outcome import TurnResult
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.persistence.ports.results import InsertResult


class TurnResultRepository(Protocol):
    async def get(self, traversal_id: TraversalId, turn_id: TurnId) -> TurnResult | None: ...

    async def put(self, result: TurnResult) -> InsertResult[TurnResult]:
        """Save the outcome of a turn once (`Created`); a second put returns the first
        (`Existing`)."""
        ...
