"""Memory twin of `PostgresModelCallRepository`."""

from uuid import UUID

from engine.domain.model_call import ModelCall
from engine.domain.traversal import TraversalId
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.results import Cursor, Page

MODEL_CALLS: Collection[UUID, ModelCall] = Collection("engine.model_call")
NO_VISIT = -1
"""Sort key of a call without a visit (same as the Postgres `coalesce`)."""


def _key(call: ModelCall) -> tuple[int, UUID]:
    seq = call.visit_seq if call.visit_seq is not None else NO_VISIT
    return seq, call.model_call_id


class MemoryModelCallRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def record(self, call: ModelCall) -> None:
        rows = self._transaction().rows(MODEL_CALLS)
        if call.model_call_id in rows:
            raise ValueError(f"model call {call.model_call_id} is already recorded")
        rows[call.model_call_id] = call

    async def list_for_traversal(
        self, traversal_id: TraversalId, *, limit: int, after: Cursor | None = None
    ) -> Page[ModelCall]:
        position: tuple[int, UUID] | None = None
        if after is not None:
            seq, _, call_id = after.token.partition(":")
            position = (int(seq), UUID(call_id))
        calls = sorted(
            (
                c
                for c in self._transaction().latest_rows(MODEL_CALLS).values()
                if c.traversal_id == traversal_id and (position is None or _key(c) > position)
            ),
            key=_key,
        )
        items = tuple(calls[:limit])
        last = items[-1] if items else None
        cursor = (
            Cursor("{}:{}".format(*_key(last))) if last is not None and len(calls) > limit else None
        )
        return Page(items=items, next_cursor=cursor)
