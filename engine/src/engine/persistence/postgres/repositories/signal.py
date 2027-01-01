"""Postgres `SignalRepository`: dedupe by `(traversal_id, dedupe_key)`, consume at most once."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, any_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.signal import SignalKind, StoredSignal
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.wait import WaitKind
from engine.persistence.ports.errors import ConcurrencyConflict, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.signal import signal_from_row, signal_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import traversal as t
from engine.persistence.postgres.tables import traversal_signal as s
from engine.persistence.postgres.tables import traversal_wait as w

PAUSED = (
    TraversalStatus.AWAITING_INPUT.value,
    TraversalStatus.WAITING_EVENT.value,
    TraversalStatus.WAITING_TIMER.value,
    TraversalStatus.WAITING_HUMAN.value,
)


class PostgresSignalRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def store(self, signal: StoredSignal) -> InsertResult[StoredSignal]:
        statement = (
            insert(s)
            .values(**signal_to_row(signal))
            .on_conflict_do_nothing(index_elements=[s.c.traversal_id, s.c.dedupe_key])
            .returning(s.c.signal_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(signal)
        query = select(s).where(
            s.c.traversal_id == signal.traversal_id,
            s.c.dedupe_key == signal.signal.dedupe_key,
        )
        row = (await self._connection().execute(query)).first()
        if row is None:
            raise ConcurrencyConflict(f"signal {signal.signal.dedupe_key!r} vanished")
        return Existing(signal_from_row(row._mapping))

    async def list_pending(self, traversal_id: TraversalId, *, limit: int) -> list[StoredSignal]:
        query = (
            select(s)
            .where(s.c.traversal_id == traversal_id, s.c.consumed_at.is_(None))
            .order_by(s.c.received_at, s.c.signal_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [signal_from_row(row._mapping) for row in rows]

    async def mark_consumed(
        self, signal_id: UUID, *, visit_seq: int, now: datetime
    ) -> StoredSignal:
        statement = (
            update(s)
            .where(s.c.signal_id == signal_id, s.c.consumed_at.is_(None))
            .values(consumed_at=now, consumed_visit_seq=visit_seq)
            .returning(s)
        )
        row = (await self._connection().execute(statement)).first()
        if row is not None:
            return signal_from_row(row._mapping)
        found = (
            await self._connection().execute(
                select(s.c.signal_id).where(s.c.signal_id == signal_id)
            )
        ).first()
        if found is None:
            raise NotFound(f"signal {signal_id} does not exist")
        raise ConcurrencyConflict(f"signal {signal_id} was already consumed")

    async def list_deliverable(self, *, limit: int) -> list[TraversalId]:
        """Paused traversals with a pending signal their pause can take now (the same rules as
        `runtime.matching`); an early signal for a wait that opens later is not listed, the wake
        that opens the wait reads the mailbox."""
        newest = func.max(s.c.received_at)
        key_agrees = or_(
            s.c.correlation_key.is_(None),
            w.c.event_key.is_(None),
            s.c.correlation_key == w.c.event_key,
        )
        takes_now = and_(
            t.c.status != TraversalStatus.AWAITING_INPUT.value,
            or_(
                and_(
                    s.c.kind == SignalKind.AGENT_RELEASE.value,
                    w.c.kind == WaitKind.HUMAN.value,
                ),
                and_(
                    w.c.kind == WaitKind.EVENT.value,
                    key_agrees,
                    or_(
                        and_(s.c.kind == SignalKind.EVENT.value, s.c.source == w.c.event_source),
                        and_(
                            s.c.kind == SignalKind.HINT.value,
                            s.c.source == any_(w.c.hint_sources),
                        ),
                    ),
                ),
            ),
        )
        query = (
            select(s.c.traversal_id)
            .join(t, t.c.traversal_id == s.c.traversal_id)
            .outerjoin(w, w.c.traversal_id == s.c.traversal_id)
            .where(
                s.c.consumed_at.is_(None),
                t.c.status.in_(PAUSED),
                or_(s.c.kind == SignalKind.TIMER_FIRED.value, takes_now),
            )
            .group_by(s.c.traversal_id)
            .order_by(newest.desc(), s.c.traversal_id)
            .limit(limit)
        )
        rows = (await self._connection().execute(query)).all()
        return [TraversalId(row.traversal_id) for row in rows]
