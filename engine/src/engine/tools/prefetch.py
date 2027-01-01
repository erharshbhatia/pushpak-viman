"""Read and publish only conversation-scoped prefetch data."""

from datetime import datetime, timedelta

from engine.domain.conversation import ConversationId
from engine.domain.prefetch import PrefetchSnapshot
from engine.domain.values import JsonValue
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.tools.results import CallScope


class PrefetchSnapshots:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow_factory = uow_factory

    async def load(self, scope: CallScope, *, now: datetime) -> PrefetchSnapshot | None:
        async with self._uow_factory() as uow:
            conversation_id = await _conversation(uow, scope)
            if conversation_id is None:
                return None
            return await uow.prefetch_snapshots.load(conversation_id, now=now)

    async def publish(
        self,
        conversation_id: ConversationId,
        package: str,
        sections: dict[str, JsonValue],
        *,
        fetched_at: datetime,
        max_age: timedelta,
    ) -> None:
        snapshot = PrefetchSnapshot(
            fetched_at,
            fetched_at + max_age,
            {f"{package}:{key}": value for key, value in sections.items()},
        )
        async with self._uow_factory() as uow:
            await uow.prefetch_snapshots.save(conversation_id, snapshot)
            await uow.commit()

    async def invalidate(self, scope: CallScope, package: str, sections: frozenset[str]) -> None:
        async with self._uow_factory() as uow:
            conversation_id = await _conversation(uow, scope)
            if conversation_id is not None:
                await uow.prefetch_snapshots.invalidate(
                    conversation_id, frozenset(f"{package}:{section}" for section in sections)
                )
                await uow.commit()


async def _conversation(uow: UnitOfWork, scope: CallScope) -> ConversationId | None:
    if scope.turn_id is not None:
        turn = await uow.turns.get(scope.turn_id)
        if turn is not None:
            return turn.conversation_id
    return scope.conversation_id
