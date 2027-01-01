from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from engine.domain.conversation import ConversationId
from engine.domain.prefetch import PrefetchSnapshot
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import prefetch_snapshot as ps


class PostgresPrefetchRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def load(
        self, conversation_id: ConversationId, *, now: datetime
    ) -> PrefetchSnapshot | None:
        statement = select(
            ps.c.fetched_at, ps.c.expires_at, ps.c.sections.op("-")(ps.c.invalidated)
        ).where(ps.c.conversation_id == conversation_id, ps.c.expires_at > now)
        row = (await self._connection().execute(statement)).first()
        return PrefetchSnapshot(row[0], row[1], row[2]) if row is not None else None

    async def save(self, conversation_id: ConversationId, snapshot: PrefetchSnapshot) -> None:
        statement = insert(ps).values(
            conversation_id=conversation_id,
            fetched_at=snapshot.fetched_at,
            expires_at=snapshot.expires_at,
            sections=snapshot.sections,
            invalidated=[],
        )
        await self._connection().execute(
            statement.on_conflict_do_update(
                index_elements=[ps.c.conversation_id],
                set_={
                    "fetched_at": statement.excluded.fetched_at,
                    "expires_at": statement.excluded.expires_at,
                    "sections": statement.excluded.sections.op("-")(ps.c.invalidated),
                },
                where=ps.c.fetched_at.is_(None) | (ps.c.fetched_at <= snapshot.fetched_at),
            )
        )

    async def invalidate(self, conversation_id: ConversationId, sections: frozenset[str]) -> None:
        statement = insert(ps).values(
            conversation_id=conversation_id, sections={}, invalidated=sorted(sections)
        )
        await self._connection().execute(
            statement.on_conflict_do_update(
                index_elements=[ps.c.conversation_id],
                set_={
                    "sections": ps.c.sections.op("-")(statement.excluded.invalidated),
                    "invalidated": ps.c.invalidated.concat(statement.excluded.invalidated),
                },
            )
        )
