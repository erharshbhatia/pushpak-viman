"""Postgres `TurnResultRepository`: one saved outcome per `(traversal_id, turn_id)`."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from engine.domain.outcome import TurnResult
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.turn_result import (
    turn_result_from_row,
    turn_result_to_row,
)
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import turn_result as r


class PostgresTurnResultRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def get(self, traversal_id: TraversalId, turn_id: TurnId) -> TurnResult | None:
        query = select(r).where(r.c.traversal_id == traversal_id, r.c.turn_id == turn_id)
        row = (await self._connection().execute(query)).first()
        return turn_result_from_row(row._mapping) if row is not None else None

    async def put(self, result: TurnResult) -> InsertResult[TurnResult]:
        statement = (
            insert(r)
            .values(**turn_result_to_row(result))
            .on_conflict_do_nothing(index_elements=[r.c.traversal_id, r.c.turn_id])
            .returning(r.c.turn_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(result)
        existing = await self.get(TraversalId(result.traversal_id), TurnId(result.turn_id))
        if existing is None:
            raise ConcurrencyConflict(f"turn result {result.turn_id} vanished")
        return Existing(existing)
