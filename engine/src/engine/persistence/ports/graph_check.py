"""`GraphCheckRunRepository` (`graph_check_run`): queued scenario checks of drafts."""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Protocol

from engine.domain.graph_check import CheckRun, CheckRunId, CheckRunKind, CheckRunStatus
from engine.domain.values import JsonValue
from engine.persistence.ports.results import InsertResult


class GraphCheckRunRepository(Protocol):
    async def create(self, run: CheckRun) -> InsertResult[CheckRun]:
        """Insert a check run (normally PENDING). A repeated `check_id` inserts nothing and
        returns the stored run (`Existing`)."""
        ...

    async def get(self, check_id: CheckRunId) -> CheckRun | None: ...

    async def claim_next(
        self, *, owner: str, now: datetime, lease: timedelta, max_attempts: int
    ) -> CheckRun | None:
        """Claim the oldest claimable run: PENDING, or RUNNING with a lease that expired
        before `now` (its worker died), and in both cases `attempts < max_attempts`. The run
        becomes RUNNING with `lease_owner = owner`, `lease_expires_at = now + lease`,
        `attempts + 1`, and `started_at = now` unless an earlier claim already set it.

        Rows locked by a concurrent unit of work are skipped (`SKIP LOCKED`), so two
        claimers never get the same run. Returns None when nothing is claimable. A RUNNING
        run whose lease expired after `max_attempts` claims is left for `claim_exhausted`."""
        ...

    async def claim_exhausted(
        self, *, owner: str, now: datetime, lease: timedelta, max_attempts: int
    ) -> CheckRun | None:
        """Claim the oldest run that used up its attempts: RUNNING, lease expired before
        `now`, `attempts >= max_attempts`. It gets the lease exactly as `claim_next` gives it,
        but `attempts` and `started_at` are unchanged. The sweeper then records it
        with `finish(..., status=ERROR)` under the same lease. Same `SKIP LOCKED`
        exclusivity as `claim_next`; None when nothing is exhausted."""
        ...

    async def extend_lease(
        self, check_id: CheckRunId, *, owner: str, now: datetime, lease: timedelta
    ) -> CheckRun:
        """Set `lease_expires_at = now + lease` on a run RUNNING under `owner` (a long check
        keeps its lease). Raises `NotFound` for an unknown run and `LeaseLost` unless the run
        is RUNNING under `owner`."""
        ...

    async def finish(
        self,
        check_id: CheckRunId,
        *,
        owner: str,
        status: CheckRunStatus,
        report: Mapping[str, JsonValue] | None,
        now: datetime,
    ) -> CheckRun:
        """Record the final `status` (PASSED, FAILED or ERROR), `report` and
        `finished_at = now`. Raises `NotFound` for an unknown run and `LeaseLost` unless the
        run is RUNNING under `owner` (another worker reclaimed it). `ValueError` for a
        non-final status (a programmer error)."""
        ...

    async def latest_for(
        self,
        tenant_id: str,
        graph_id: str,
        *,
        draft_revision: int,
        candidate_checksum: str,
        kind: CheckRunKind | None = CheckRunKind.GATE,
    ) -> CheckRun | None:
        """The most recently requested run (ties broken by the larger `check_id`) for exactly
        this candidate: the draft revision and `candidate_checksum(spec, scenarios)` of its
        content. Defaults to GATE for publishing; pass None to include both kinds.
        A run of an earlier, deleted draft that reused the
        revision number matches only if it checked the same spec and scenarios."""
        ...

    async def latest_for_version(
        self, tenant_id: str, graph_id: str, *, version: int, candidate_checksum: str
    ) -> CheckRun | None:
        """The most recently requested run of a published version's tests with
        this `candidate_checksum` (ties broken by the larger `check_id`), or None."""
        ...
