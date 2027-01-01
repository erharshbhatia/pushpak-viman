"""Postgres `GraphCheckRunRepository`: `claim_next` / `claim_exhausted` are `FOR UPDATE SKIP
LOCKED` over the claimable index, then a lease; `extend_lease` and `finish` are fenced by the
lease owner."""

from collections.abc import Mapping
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, Executable, func, select, update
from sqlalchemy.dialects.postgresql import insert

from engine.domain.graph_check import CheckRun, CheckRunId, CheckRunKind, CheckRunStatus
from engine.domain.values import JsonValue
from engine.persistence.ports.errors import ConcurrencyConflict, LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult
from engine.persistence.postgres.mappers.graph_check import check_run_from_row, check_run_to_row
from engine.persistence.postgres.source import ConnectionSource
from engine.persistence.postgres.tables import graph_check_run as c

_RUNNING = CheckRunStatus.RUNNING.value


def _expired(now: datetime) -> ColumnElement[bool]:
    """RUNNING with a lease that expired before `now`: its worker died."""
    return (c.c.status == _RUNNING) & (c.c.lease_expires_at < now)


class PostgresGraphCheckRunRepository:
    def __init__(self, connection: ConnectionSource) -> None:
        self._connection = connection

    async def create(self, run: CheckRun) -> InsertResult[CheckRun]:
        statement = (
            insert(c)
            .values(**check_run_to_row(run))
            .on_conflict_do_nothing(index_elements=[c.c.check_id])
            .returning(c.c.check_id)
        )
        if (await self._connection().execute(statement)).first() is not None:
            return Created(run)
        existing = await self.get(run.check_id)
        if existing is None:
            raise ConcurrencyConflict(f"check run {run.check_id} vanished")
        return Existing(existing)

    async def get(self, check_id: CheckRunId) -> CheckRun | None:
        return await self._one(select(c).where(c.c.check_id == check_id))

    async def claim_next(
        self, *, owner: str, now: datetime, lease: timedelta, max_attempts: int
    ) -> CheckRun | None:
        pending = c.c.status == CheckRunStatus.PENDING.value
        claimable = (pending | _expired(now)) & (c.c.attempts < max_attempts)
        values = {
            "attempts": c.c.attempts + 1,
            "started_at": func.coalesce(c.c.started_at, now),
        }
        return await self._claim(claimable, owner=owner, now=now, lease=lease, values=values)

    async def claim_exhausted(
        self, *, owner: str, now: datetime, lease: timedelta, max_attempts: int
    ) -> CheckRun | None:
        exhausted = _expired(now) & (c.c.attempts >= max_attempts)
        return await self._claim(exhausted, owner=owner, now=now, lease=lease, values={})

    async def extend_lease(
        self, check_id: CheckRunId, *, owner: str, now: datetime, lease: timedelta
    ) -> CheckRun:
        statement = (
            update(c)
            .where(c.c.check_id == check_id, c.c.status == _RUNNING, c.c.lease_owner == owner)
            .values(lease_expires_at=now + lease)
            .returning(c)
        )
        extended = await self._one(statement)
        if extended is not None:
            return extended
        raise await self._not_running(check_id, owner)

    async def finish(
        self,
        check_id: CheckRunId,
        *,
        owner: str,
        status: CheckRunStatus,
        report: Mapping[str, JsonValue] | None,
        now: datetime,
    ) -> CheckRun:
        if not status.is_final:
            raise ValueError(f"finish needs a final status, not {status}")
        statement = (
            update(c)
            .where(c.c.check_id == check_id, c.c.status == _RUNNING, c.c.lease_owner == owner)
            .values(
                status=status.value,
                report=dict(report) if report is not None else None,
                finished_at=now,
            )
            .returning(c)
        )
        finished = await self._one(statement)
        if finished is not None:
            return finished
        raise await self._not_running(check_id, owner)

    async def latest_for(
        self,
        tenant_id: str,
        graph_id: str,
        *,
        draft_revision: int,
        candidate_checksum: str,
        kind: CheckRunKind | None = CheckRunKind.GATE,
    ) -> CheckRun | None:
        query = (
            select(c)
            .where(
                c.c.tenant_id == tenant_id,
                c.c.graph_id == graph_id,
                c.c.candidate_checksum == candidate_checksum,
                c.c.draft_revision == draft_revision,
            )
            .order_by(c.c.requested_at.desc(), c.c.check_id.desc())
            .limit(1)
        )
        if kind is not None:
            query = query.where(c.c.kind == kind.value)
        return await self._one(query)

    async def latest_for_version(
        self, tenant_id: str, graph_id: str, *, version: int, candidate_checksum: str
    ) -> CheckRun | None:
        return await self._one(
            select(c)
            .where(
                c.c.tenant_id == tenant_id,
                c.c.graph_id == graph_id,
                c.c.graph_version == version,
                c.c.candidate_checksum == candidate_checksum,
            )
            .order_by(c.c.requested_at.desc(), c.c.check_id.desc())
            .limit(1)
        )

    async def _claim(
        self,
        condition: ColumnElement[bool],
        *,
        owner: str,
        now: datetime,
        lease: timedelta,
        values: Mapping[str, object],
    ) -> CheckRun | None:
        """Lock the oldest run matching `condition` (skipping locked rows) and lease it."""
        candidate = (
            select(c.c.check_id)
            .where(condition)
            .order_by(c.c.requested_at, c.c.check_id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        locked = (await self._connection().execute(candidate)).first()
        if locked is None:
            return None
        statement = (
            update(c)
            .where(c.c.check_id == locked.check_id)
            .values(status=_RUNNING, lease_owner=owner, lease_expires_at=now + lease, **values)
            .returning(c)
        )
        return await self._one(statement)

    async def _not_running(self, check_id: CheckRunId, owner: str) -> Exception:
        if await self.get(check_id) is None:
            return NotFound(f"check run {check_id} does not exist")
        return LeaseLost(f"check run {check_id} is not running under {owner}")

    async def _one(self, statement: Executable) -> CheckRun | None:
        row = (await self._connection().execute(statement)).first()
        return check_run_from_row(row._mapping) if row is not None else None
