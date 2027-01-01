"""Contract suite: `GraphCheckRunRepository` (both backends): idempotent create, `claim_next`
exclusivity (SKIP LOCKED), lease reclaim and the attempt cap, `claim_exhausted`, lease-fenced
`extend_lease` and `finish`, `latest_for` by candidate."""

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from engine.domain.graph_check import (
    CheckRun,
    CheckRunId,
    CheckRunKind,
    CheckRunStatus,
    candidate_checksum,
)
from engine.domain.values import JsonValue
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.results import Created, Existing
from engine.persistence.ports.uow import UnitOfWork
from tests.persistence.contracts.builders import AT, LEASE, OWNER, TENANT, new_id

type Factory = Callable[[], UnitOfWork]
REPORT: dict[str, JsonValue] = {"scenarios": [{"name": "happy", "status": "PASSED"}]}
MAX = 3
SPEC: dict[str, JsonValue] = {"graph": {"id": "survey"}}
CANDIDATE = candidate_checksum(SPEC, [])


def check_run(
    *,
    graph_id: str = "survey",
    revision: int = 1,
    requested_at: datetime = AT,
    checksum: str = CANDIDATE,
) -> CheckRun:
    return CheckRun(
        check_id=CheckRunId(new_id()),
        tenant_id=TENANT,
        graph_id=graph_id,
        draft_revision=revision,
        candidate_checksum=checksum,
        status=CheckRunStatus.PENDING,
        requested_at=requested_at,
        requested_by="alice",
    )


async def seed(uow_factory: Factory, *runs: CheckRun) -> None:
    async with uow_factory() as uow:
        for run in runs:
            await uow.graph_check_runs.create(run)
        await uow.commit()


async def test_create_returns_created_then_existing(uow_factory: Factory) -> None:
    run = check_run()
    async with uow_factory() as uow:
        assert await uow.graph_check_runs.create(run) == Created(run)
        await uow.commit()
    async with uow_factory() as uow:
        assert await uow.graph_check_runs.create(run) == Existing(run)
        assert await uow.graph_check_runs.get(run.check_id) == run
        assert await uow.graph_check_runs.get(CheckRunId(new_id())) is None


async def test_claim_retains_gate_scenario_ids(uow_factory: Factory) -> None:
    run = replace(check_run(), scenario_ids=("T2",))
    await seed(uow_factory, run)
    async with uow_factory() as uow:
        claimed = await uow.graph_check_runs.claim_next(
            owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX
        )
        assert claimed is not None
        assert claimed.scenario_ids == ("T2",)


async def test_claim_next_takes_the_oldest_pending_run_under_a_lease(uow_factory: Factory) -> None:
    newer = check_run(requested_at=AT + timedelta(seconds=5))
    older = check_run(graph_id="other")
    await seed(uow_factory, newer, older)
    async with uow_factory() as uow:
        claimed = await uow.graph_check_runs.claim_next(
            owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX
        )
        await uow.commit()
    assert claimed is not None
    assert claimed.check_id == older.check_id
    assert claimed.status is CheckRunStatus.RUNNING
    assert (claimed.lease_owner, claimed.lease_expires_at, claimed.started_at) == (
        OWNER,
        AT + LEASE,
        AT,
    )
    async with uow_factory() as uow:
        assert await uow.graph_check_runs.get(older.check_id) == claimed
        second = await uow.graph_check_runs.claim_next(
            owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX
        )
        assert second is not None
        assert second.check_id == newer.check_id
        assert (
            await uow.graph_check_runs.claim_next(
                owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX
            )
            is None
        )


async def test_a_run_locked_by_one_claimer_is_skipped_by_another(uow_factory: Factory) -> None:
    first, second = check_run(), check_run(requested_at=AT + timedelta(seconds=1))
    await seed(uow_factory, first)
    async with uow_factory() as holder, uow_factory() as other:
        taken = await holder.graph_check_runs.claim_next(
            owner="a", now=AT, lease=LEASE, max_attempts=MAX
        )
        assert taken is not None
        assert taken.check_id == first.check_id
        assert (
            await other.graph_check_runs.claim_next(
                owner="b", now=AT, lease=LEASE, max_attempts=MAX
            )
            is None
        )
    await seed(uow_factory, second)
    async with uow_factory() as holder, uow_factory() as other:
        taken = await holder.graph_check_runs.claim_next(
            owner="a", now=AT, lease=LEASE, max_attempts=MAX
        )
        also = await other.graph_check_runs.claim_next(
            owner="b", now=AT, lease=LEASE, max_attempts=MAX
        )
    assert taken is not None
    assert also is not None
    assert {taken.check_id, also.check_id} == {first.check_id, second.check_id}


async def test_an_expired_lease_is_reclaimed_and_fences_the_old_owner(
    uow_factory: Factory,
) -> None:
    run = check_run()
    await seed(uow_factory, run)
    async with uow_factory() as uow:
        await uow.graph_check_runs.claim_next(owner="a", now=AT, lease=LEASE, max_attempts=MAX)
        await uow.commit()
    async with uow_factory() as uow:
        assert (
            await uow.graph_check_runs.claim_next(
                owner="b", now=AT + LEASE, lease=LEASE, max_attempts=MAX
            )
            is None
        )
        later = AT + LEASE + timedelta(seconds=1)
        reclaimed = await uow.graph_check_runs.claim_next(
            owner="b", now=later, lease=LEASE, max_attempts=MAX
        )
        await uow.commit()
    assert reclaimed is not None
    # The reclaim counts a second attempt and keeps the first claim's `started_at`.
    assert (reclaimed.lease_owner, reclaimed.started_at, reclaimed.attempts) == ("b", AT, 2)
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.graph_check_runs.finish(
                run.check_id, owner="a", status=CheckRunStatus.PASSED, report=REPORT, now=later
            )


async def test_finish_records_status_and_report_for_the_lease_owner(uow_factory: Factory) -> None:
    run = check_run()
    await seed(uow_factory, run)
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.graph_check_runs.finish(
                run.check_id, owner=OWNER, status=CheckRunStatus.PASSED, report=None, now=AT
            )
    async with uow_factory() as uow:
        await uow.graph_check_runs.claim_next(owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX)
        done_at = AT + timedelta(seconds=9)
        finished = await uow.graph_check_runs.finish(
            run.check_id, owner=OWNER, status=CheckRunStatus.FAILED, report=REPORT, now=done_at
        )
        await uow.commit()
    assert (finished.status, finished.report, finished.finished_at) == (
        CheckRunStatus.FAILED,
        REPORT,
        done_at,
    )
    async with uow_factory() as uow:
        assert await uow.graph_check_runs.get(run.check_id) == finished
        assert (
            await uow.graph_check_runs.claim_next(
                owner=OWNER, now=done_at, lease=LEASE, max_attempts=MAX
            )
            is None
        )
        with pytest.raises(LeaseLost):
            await uow.graph_check_runs.finish(
                run.check_id, owner=OWNER, status=CheckRunStatus.PASSED, report=None, now=done_at
            )


async def test_finish_refuses_unknown_runs_and_non_final_statuses(uow_factory: Factory) -> None:
    async with uow_factory() as uow:
        with pytest.raises(NotFound):
            await uow.graph_check_runs.finish(
                CheckRunId(new_id()), owner=OWNER, status=CheckRunStatus.ERROR, report=None, now=AT
            )
        with pytest.raises(ValueError, match="final status"):
            await uow.graph_check_runs.finish(
                CheckRunId(new_id()),
                owner=OWNER,
                status=CheckRunStatus.RUNNING,
                report=None,
                now=AT,
            )


async def test_latest_for_returns_the_newest_run_of_one_candidate(uow_factory: Factory) -> None:
    old = check_run(revision=2)
    new = check_run(revision=2, requested_at=AT + timedelta(minutes=1))
    other_revision = check_run(revision=3, requested_at=AT + timedelta(minutes=2))
    await seed(uow_factory, new, old, other_revision)
    async with uow_factory() as uow:
        runs = uow.graph_check_runs

        async def latest(
            graph_id: str, revision: int, checksum: str = CANDIDATE
        ) -> CheckRun | None:
            return await runs.latest_for(
                TENANT, graph_id, draft_revision=revision, candidate_checksum=checksum
            )

        assert await latest("survey", 2) == new
        assert await latest("survey", 3) == other_revision
        assert await latest("survey", 1) is None
        assert await latest("other", 2) is None
        assert await latest("survey", 2, "another-candidate") is None


async def test_latest_for_breaks_a_requested_at_tie_on_check_id(uow_factory: Factory) -> None:
    first, second = check_run(), check_run()
    await seed(uow_factory, first, second)
    async with uow_factory() as uow:
        latest = await uow.graph_check_runs.latest_for(
            TENANT, "survey", draft_revision=1, candidate_checksum=CANDIDATE
        )
    assert latest == max(first, second, key=lambda run: run.check_id)


async def test_latest_for_filters_explores_and_preserves_their_selection(
    uow_factory: Factory,
) -> None:
    gate = check_run()
    explore = replace(
        check_run(requested_at=AT + timedelta(minutes=1)),
        kind=CheckRunKind.EXPLORE,
        suggestion_ids=(new_id(), new_id()),
    )
    await seed(uow_factory, gate, explore)
    async with uow_factory() as uow:
        runs = uow.graph_check_runs
        assert (
            await runs.latest_for(
                TENANT,
                "survey",
                draft_revision=1,
                candidate_checksum=CANDIDATE,
            )
            == gate
        )
        assert (
            await runs.latest_for(
                TENANT,
                "survey",
                draft_revision=1,
                candidate_checksum=CANDIDATE,
                kind=None,
            )
            == explore
        )
        assert await runs.get(explore.check_id) == explore


async def test_latest_for_ignores_a_run_of_a_deleted_draft_at_the_same_revision(
    uow_factory: Factory,
) -> None:
    # A PASSED run of revision 1 of a draft that was later deleted...
    passed = check_run(checksum=candidate_checksum(SPEC, [{"name": "happy"}]))
    await seed(uow_factory, passed)
    async with uow_factory() as uow:
        await uow.graph_check_runs.claim_next(owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX)
        await uow.graph_check_runs.finish(
            passed.check_id, owner=OWNER, status=CheckRunStatus.PASSED, report=REPORT, now=AT
        )
        await uow.commit()
    # ...does not gate a recreated draft, again at revision 1, with different scenarios.
    recreated = candidate_checksum(SPEC, [{"name": "happy"}, {"name": "sad"}])
    async with uow_factory() as uow:
        assert (
            await uow.graph_check_runs.latest_for(
                TENANT, "survey", draft_revision=1, candidate_checksum=recreated
            )
            is None
        )


async def test_claim_next_counts_attempts_keeps_started_at_and_stops_at_the_cap(
    uow_factory: Factory,
) -> None:
    run = check_run()
    await seed(uow_factory, run)
    now = AT
    for attempt in range(1, 3):
        async with uow_factory() as uow:
            claimed = await uow.graph_check_runs.claim_next(
                owner=f"w{attempt}", now=now, lease=LEASE, max_attempts=2
            )
            await uow.commit()
        assert claimed is not None
        assert (claimed.attempts, claimed.started_at, claimed.lease_owner) == (
            attempt,
            AT,
            f"w{attempt}",
        )
        now = now + LEASE + timedelta(seconds=1)
    async with uow_factory() as uow:
        runs = uow.graph_check_runs
        assert await runs.claim_next(owner="w3", now=now, lease=LEASE, max_attempts=2) is None
        # A larger cap makes it claimable again (the cap is the caller's setting).
        again = await runs.claim_next(owner="w3", now=now, lease=LEASE, max_attempts=3)
    assert again is not None
    assert again.attempts == 3


async def test_claim_exhausted_leases_a_run_out_of_attempts_for_the_sweeper(
    uow_factory: Factory,
) -> None:
    run, fresh = check_run(), check_run(requested_at=AT + timedelta(seconds=1))
    await seed(uow_factory, run)
    async with uow_factory() as uow:
        await uow.graph_check_runs.claim_next(owner="w1", now=AT, lease=LEASE, max_attempts=1)
        await uow.commit()
    await seed(uow_factory, fresh)
    later = AT + LEASE + timedelta(seconds=1)
    async with uow_factory() as uow:
        runs = uow.graph_check_runs
        # Not exhausted while its lease is live.
        assert (
            await runs.claim_exhausted(owner="sweep", now=AT, lease=LEASE, max_attempts=1) is None
        )
        swept = await runs.claim_exhausted(owner="sweep", now=later, lease=LEASE, max_attempts=1)
        assert swept is not None
        assert (swept.check_id, swept.status, swept.lease_owner, swept.attempts) == (
            run.check_id,
            CheckRunStatus.RUNNING,
            "sweep",
            1,
        )
        assert swept.started_at == AT
        assert swept.lease_expires_at == later + LEASE
        # The PENDING run is not exhausted, and the swept one is no longer claimable.
        assert (
            await runs.claim_exhausted(owner="sweep", now=later, lease=LEASE, max_attempts=1)
            is None
        )
        errored = await runs.finish(
            run.check_id, owner="sweep", status=CheckRunStatus.ERROR, report=None, now=later
        )
        await uow.commit()
    assert errored.status is CheckRunStatus.ERROR
    async with uow_factory() as uow:
        claimed = await uow.graph_check_runs.claim_next(
            owner="w2", now=later, lease=LEASE, max_attempts=1
        )
    assert claimed is not None
    assert claimed.check_id == fresh.check_id


async def test_extend_lease_is_fenced_by_the_lease_owner(uow_factory: Factory) -> None:
    run = check_run()
    await seed(uow_factory, run)
    async with uow_factory() as uow:
        with pytest.raises(LeaseLost):
            await uow.graph_check_runs.extend_lease(run.check_id, owner=OWNER, now=AT, lease=LEASE)
        with pytest.raises(NotFound):
            await uow.graph_check_runs.extend_lease(
                CheckRunId(new_id()), owner=OWNER, now=AT, lease=LEASE
            )
    async with uow_factory() as uow:
        await uow.graph_check_runs.claim_next(owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX)
        await uow.commit()
    later = AT + timedelta(seconds=30)
    async with uow_factory() as uow:
        extended = await uow.graph_check_runs.extend_lease(
            run.check_id, owner=OWNER, now=later, lease=LEASE
        )
        await uow.commit()
    assert (extended.lease_expires_at, extended.attempts) == (later + LEASE, 1)
    async with uow_factory() as uow:
        assert await uow.graph_check_runs.get(run.check_id) == extended
        # Not reclaimable at the old expiry any more.
        just_after_first_lease = AT + LEASE + timedelta(seconds=1)
        assert (
            await uow.graph_check_runs.claim_next(
                owner="b", now=just_after_first_lease, lease=LEASE, max_attempts=MAX
            )
            is None
        )
        with pytest.raises(LeaseLost):
            await uow.graph_check_runs.extend_lease(run.check_id, owner="b", now=later, lease=LEASE)


async def test_finish_stores_a_copy_of_the_report(uow_factory: Factory) -> None:
    run = check_run()
    await seed(uow_factory, run)
    report: dict[str, JsonValue] = {"scenarios": []}
    async with uow_factory() as uow:
        await uow.graph_check_runs.claim_next(owner=OWNER, now=AT, lease=LEASE, max_attempts=MAX)
        await uow.graph_check_runs.finish(
            run.check_id, owner=OWNER, status=CheckRunStatus.PASSED, report=report, now=AT
        )
        await uow.commit()
    report["scenarios"] = ["mutated"]
    async with uow_factory() as uow:
        stored = await uow.graph_check_runs.get(run.check_id)
    assert stored is not None
    assert stored.report == {"scenarios": []}


async def test_a_version_run_stores_its_version_and_no_draft_revision(uow_factory: Factory) -> None:
    run = replace(check_run(), draft_revision=None, graph_version=3)
    await seed(uow_factory, run)
    async with uow_factory() as uow:
        stored = await uow.graph_check_runs.get(run.check_id)
    assert stored is not None
    assert (stored.draft_revision, stored.graph_version) == (None, 3)


async def test_latest_for_version_reads_only_that_versions_runs(uow_factory: Factory) -> None:
    old = replace(check_run(), draft_revision=None, graph_version=3)
    new = replace(
        check_run(requested_at=AT + timedelta(minutes=1)), draft_revision=None, graph_version=3
    )
    other = replace(
        check_run(requested_at=AT + timedelta(minutes=2)), draft_revision=None, graph_version=4
    )
    draft_run = check_run(requested_at=AT + timedelta(minutes=3))
    await seed(uow_factory, old, new, other, draft_run)
    async with uow_factory() as uow:
        runs = uow.graph_check_runs
        latest = await runs.latest_for_version(
            new.tenant_id, new.graph_id, version=3, candidate_checksum=new.candidate_checksum
        )
        none = await runs.latest_for_version(
            new.tenant_id, new.graph_id, version=9, candidate_checksum=new.candidate_checksum
        )
    assert latest == new
    assert none is None
