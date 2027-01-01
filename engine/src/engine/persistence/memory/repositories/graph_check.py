"""Memory twin of `PostgresGraphCheckRunRepository`.

`claim_next` and `claim_exhausted` emulate `FOR UPDATE SKIP LOCKED`: they lock the
oldest matching run and skip any a concurrent unit of work has locked, so two claimers never
get the same run.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta

from engine.domain.graph_check import CheckRun, CheckRunId, CheckRunKind, CheckRunStatus
from engine.domain.values import JsonValue
from engine.persistence.memory.repositories.locking import lock_or_conflict
from engine.persistence.memory.source import TransactionSource
from engine.persistence.memory.store import Collection
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing, InsertResult

RUNS: Collection[CheckRunId, CheckRun] = Collection("engine.graph_check_run")


def _is_expired(run: CheckRun, now: datetime) -> bool:
    expires = run.lease_expires_at
    return run.status is CheckRunStatus.RUNNING and expires is not None and expires < now


type Condition = Callable[[CheckRun], bool]


class MemoryGraphCheckRunRepository:
    def __init__(self, transaction: TransactionSource) -> None:
        self._transaction = transaction

    async def create(self, run: CheckRun) -> InsertResult[CheckRun]:
        transaction = self._transaction()
        lock_or_conflict(transaction, RUNS, run.check_id)
        rows = transaction.rows(RUNS)
        existing = rows.get(run.check_id)
        if existing is not None:
            return Existing(existing)
        rows[run.check_id] = run
        return Created(run)

    async def get(self, check_id: CheckRunId) -> CheckRun | None:
        return self._transaction().latest_rows(RUNS).get(check_id)

    async def claim_next(
        self, *, owner: str, now: datetime, lease: timedelta, max_attempts: int
    ) -> CheckRun | None:
        def claimable(run: CheckRun) -> bool:
            pending = run.status is CheckRunStatus.PENDING
            return (pending or _is_expired(run, now)) and run.attempts < max_attempts

        def lease_it(run: CheckRun) -> CheckRun:
            return replace(
                run,
                status=CheckRunStatus.RUNNING,
                lease_owner=owner,
                lease_expires_at=now + lease,
                attempts=run.attempts + 1,
                started_at=run.started_at if run.started_at is not None else now,
            )

        return self._claim(claimable, lease_it)

    async def claim_exhausted(
        self, *, owner: str, now: datetime, lease: timedelta, max_attempts: int
    ) -> CheckRun | None:
        def exhausted(run: CheckRun) -> bool:
            return _is_expired(run, now) and run.attempts >= max_attempts

        def lease_it(run: CheckRun) -> CheckRun:
            return replace(run, lease_owner=owner, lease_expires_at=now + lease)

        return self._claim(exhausted, lease_it)

    async def extend_lease(
        self, check_id: CheckRunId, *, owner: str, now: datetime, lease: timedelta
    ) -> CheckRun:
        rows, stored = self._running(check_id, owner)
        extended = replace(stored, lease_expires_at=now + lease)
        rows[check_id] = extended
        return extended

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
        rows, stored = self._running(check_id, owner)
        report_copy = dict(report) if report is not None else None
        finished = replace(stored, status=status, report=report_copy, finished_at=now)
        rows[check_id] = finished
        return finished

    async def latest_for(
        self,
        tenant_id: str,
        graph_id: str,
        *,
        draft_revision: int,
        candidate_checksum: str,
        kind: CheckRunKind | None = CheckRunKind.GATE,
    ) -> CheckRun | None:
        wanted = (tenant_id, graph_id, draft_revision, candidate_checksum)
        runs = [
            run
            for run in self._transaction().latest_rows(RUNS).values()
            if (run.tenant_id, run.graph_id, run.draft_revision, run.candidate_checksum) == wanted
            and (kind is None or run.kind is kind)
        ]
        return max(runs, key=lambda run: (run.requested_at, run.check_id), default=None)

    async def latest_for_version(
        self, tenant_id: str, graph_id: str, *, version: int, candidate_checksum: str
    ) -> CheckRun | None:
        wanted = (tenant_id, graph_id, version, candidate_checksum)
        runs = [
            run
            for run in self._transaction().latest_rows(RUNS).values()
            if (run.tenant_id, run.graph_id, run.graph_version, run.candidate_checksum) == wanted
        ]
        return max(runs, key=lambda run: (run.requested_at, run.check_id), default=None)

    def _claim(
        self, condition: Condition, lease_it: Callable[[CheckRun], CheckRun]
    ) -> CheckRun | None:
        transaction = self._transaction()
        candidates = sorted(
            (run for run in transaction.latest_rows(RUNS).values() if condition(run)),
            key=lambda run: (run.requested_at, run.check_id),
        )
        for candidate in candidates:
            if not transaction.try_lock_latest(RUNS, candidate.check_id):
                continue  # SKIP LOCKED
            rows = transaction.rows(RUNS)
            latest = rows.get(candidate.check_id)
            if latest is None or not condition(latest):
                continue
            claimed = lease_it(latest)
            rows[candidate.check_id] = claimed
            return claimed
        return None

    def _running(
        self, check_id: CheckRunId, owner: str
    ) -> tuple[dict[CheckRunId, CheckRun], CheckRun]:
        """Lock the run and check it is RUNNING under `owner` (the lease fence)."""
        transaction = self._transaction()
        # Postgres would wait for a concurrent claimer and then find the run taken.
        if not transaction.try_lock_latest(RUNS, check_id):
            raise LeaseLost(f"check run {check_id} is being claimed by another worker")
        rows = transaction.rows(RUNS)
        stored = rows.get(check_id)
        if stored is None:
            raise NotFound(f"check run {check_id} does not exist")
        if stored.status is not CheckRunStatus.RUNNING or stored.lease_owner != owner:
            raise LeaseLost(f"check run {check_id} is not running under {owner}")
        return rows, stored
