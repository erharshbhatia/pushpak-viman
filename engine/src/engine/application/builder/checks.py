"""Scenario check runs: the publish gate's evidence.

`CheckService` queues a check for a draft's current content (refused while the draft does not
validate, when it has a `CandidateValidator`): a PENDING `graph_check_run`
keyed by the draft revision and a checksum of the saved spec, scenarios, and resolved fixtures
(the same identity the publish gate reads through `latest_for`), plus a
`CHECK_REQUESTED` audit event, in one unit of work. The worker finds it by polling every
`check_poll_s`: a check takes seconds to minutes (real Gemini), so a poll delay of
a few seconds costs nothing and needs no extra notification channel.

`CheckRunner` is that worker duty, one run at a time:
1. runs claimed `max_attempts` times whose worker died are finished ERROR ("attempts
   exhausted"; `claim_exhausted`);
2. `claim_next` takes the oldest claimable run under a lease;
3. a run whose draft is gone or whose content changed since the request is finished ERROR
   ("draft changed since the check was requested");
4. otherwise the check world is collected (the candidate, the active root graphs, the
   settings-pinned graphs, and every subgraph version they call, transitively), the
   `ScenarioChecker` runs it while a background task extends the lease every lease/3, and the
   report is stored with `finish` plus a `CHECK_FINISHED` event.

A lost lease (another worker reclaimed the run) abandons the run without writing: the new
owner finishes it. Checks never touch live traversals, and nothing a checker does (an
exception included) ends the worker.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TypeVar
from uuid import UUID

from engine.application.builder.coverage import CoverageService, CoverageWorld, report_coverage
from engine.application.builder.diagnosis import (
    Diagnosis,
    DiagnosisCategory,
    diagnose,
    suggestion_diagnosis,
)
from engine.application.builder.findings import Finding, undrivable
from engine.application.builder.fixtures import (
    collect_fixtures,
    draft_check_checksum,
    fixture_bound_checksum,
)
from engine.application.builder.ports import (
    CheckCandidate,
    CheckReport,
    InlineFixture,
    ScenarioChecker,
)
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.application.builder.validation import CandidateValidator
from engine.application.builder.world import collect_world, live_active, subgraph_refs
from engine.domain.clock import Clock
from engine.domain.graph_check import (
    CheckRun,
    CheckRunId,
    CheckRunKind,
    CheckRunStatus,
    candidate_checksum,
)
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import GraphDraft, GraphKindName, PublishedGraph
from engine.domain.graph_test_suggestion import SuggestionStatus, TestSuggestion
from engine.domain.ids import IdGenerator
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.diagnostics import Diagnostic
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import LeaseLost, NotFound
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

log = get_logger(__name__)

MAX_EXHAUSTED_PER_TICK = 20
NOT_CONFIGURED = (
    "scenario checks are not configured: set RE_BUILDER__SCENARIO_CHECKER to a "
    "`module:function` checker factory (e.g. simulator.checker:create)"
)
DRAFT_CHANGED = "draft changed since the check was requested"
ATTEMPTS_EXHAUSTED = "attempts exhausted: the worker running this check stopped {n} time(s)"

T = TypeVar("T")


def install_version_for(kind: GraphKindName, base_version: int | None, next_version: int) -> int:
    """The version a candidate runs as in its check world (the stand-in rule).

    - A root graph runs as the version publishing would give it (`next_version`), active.
    - A subgraph stands in for the version it was drafted from (`base_version`): callers pin
      `id@version` (V012), so the stored callers that pin the base version run the candidate
      and the scenarios exercise it through them. A new subgraph (no base version) runs as
      `next_version`, which only a caller in its own world could pin.
    """
    if kind is GraphKindName.SUBGRAPH and base_version is not None:
        return base_version
    return next_version


class CheckService:
    """Request and read scenario checks of drafts (the builder API's check endpoints)."""

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        checker: ScenarioChecker | None,
        tenant_id: str,
        validator: CandidateValidator | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._checker = checker
        self._tenant_id = tenant_id
        self._validator = validator

    async def request(
        self, graph_id: str, *, actor: str, scenario_ids: Sequence[str] | None = None
    ) -> CheckRun | Refused | Missing:
        """Queue a check of the draft of `graph_id` as it is saved now. A check already
        queued or running for the same revision and content is returned instead of a second
        one. With a validator, a draft that does not validate (for the validator's target) is
        refused `INVALID` with its errors: a check of it could never unlock a publish."""
        if scenario_ids is not None and not scenario_ids:
            return Refused("select at least one scenario", RefusalCode.INVALID)
        return await self._request(
            graph_id, actor=actor, scenario_ids=tuple(sorted(set(scenario_ids or ())))
        )

    async def request_explore(
        self, graph_id: str, suggestion_ids: Sequence[UUID], *, actor: str
    ) -> CheckRun | Refused | Missing:
        if not suggestion_ids or len(set(suggestion_ids)) != len(suggestion_ids):
            return Refused("select at least one distinct suggestion", RefusalCode.INVALID)
        return await self._request(graph_id, actor=actor, suggestion_ids=tuple(suggestion_ids))

    async def _request(
        self,
        graph_id: str,
        *,
        actor: str,
        suggestion_ids: tuple[UUID, ...] = (),
        scenario_ids: tuple[str, ...] = (),
    ) -> CheckRun | Refused | Missing:
        kind = CheckRunKind.EXPLORE if suggestion_ids else CheckRunKind.GATE
        if self._checker is None:
            return Refused(NOT_CONFIGURED)
        async with self._uow_factory() as uow:
            draft = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if draft is None:
                return Missing(f"no draft of {graph_id}")
            scenarios = draft.scenarios
            if suggestion_ids:
                selected = await _selected_suggestions(uow, draft, suggestion_ids)
                if isinstance(selected, Missing | Refused):
                    return selected
                scenarios, _ = _explore_inputs(selected, draft)
            elif scenario_ids:
                missing = set(scenario_ids) - {
                    scenario["id"]
                    for scenario in scenarios
                    if isinstance(scenario, dict) and isinstance(scenario.get("id"), str)
                }
                if missing:
                    return Refused(
                        f"unknown scenario ids: {', '.join(sorted(missing))}", RefusalCode.INVALID
                    )
                scenarios = _scenario_subset(scenarios, scenario_ids)
            elif not scenarios:
                return Refused(
                    f"the draft of {graph_id} has no scenarios; a publish needs at least one "
                    "passing scenario",
                    RefusalCode.NO_SCENARIOS,
                )
            diagnostics = tuple(self._checker.validate(scenarios)) if scenarios else ()
            if any(d.is_error for d in diagnostics):
                return Refused(
                    f"the scenarios of the draft of {graph_id} are invalid",
                    RefusalCode.INVALID,
                    diagnostics,
                )
            if self._validator is not None:
                report = await self._validator.validate(
                    uow,
                    draft.spec,
                    target=self._validator.env.target,
                    graph_id=graph_id,
                    kind=draft.kind,
                )
                if not report.is_valid:
                    return Refused(
                        f"the draft of {graph_id} does not validate; fix its errors first",
                        RefusalCode.INVALID,
                        report.errors,
                    )
            checksum = await draft_check_checksum(uow, draft, scenario_ids=scenario_ids)
            latest = await uow.graph_check_runs.latest_for(
                self._tenant_id,
                graph_id,
                draft_revision=draft.revision,
                candidate_checksum=checksum,
                kind=kind,
            )
            if (
                latest is not None
                and latest.suggestion_ids == suggestion_ids
                and latest.status in (CheckRunStatus.PENDING, CheckRunStatus.RUNNING)
            ):
                return latest
            now = self._clock.now()
            run = CheckRun(
                check_id=CheckRunId(self._ids.new()),
                tenant_id=self._tenant_id,
                graph_id=graph_id,
                draft_revision=draft.revision,
                candidate_checksum=checksum,
                status=CheckRunStatus.PENDING,
                requested_at=now,
                requested_by=actor,
                kind=kind,
                suggestion_ids=suggestion_ids,
                scenario_ids=scenario_ids,
            )
            stored = (await uow.graph_check_runs.create(run)).value
            await _event(
                uow,
                self._ids,
                stored,
                GraphEventKind.CHECK_REQUESTED,
                actor=actor,
                at=now,
                draft_revision=stored.draft_revision,
                candidate_checksum=stored.candidate_checksum,
            )
            await uow.commit()
        log.info("check.requested", check_id=str(stored.check_id), graph=graph_id)
        return stored

    async def request_version(
        self,
        graph_id: str,
        version: int,
        *,
        actor: str,
        scenario_ids: Sequence[str] | None = None,
    ) -> CheckRun | Refused | Missing:
        """Queue a run of a published (or retired) version's own tests, as the version is. Nothing
        is drafted and the run never counts for a publish. A run of the same version and tests
        already queued or running is returned instead of a second one."""
        if self._checker is None:
            return Refused(NOT_CONFIGURED)
        if scenario_ids is not None and not scenario_ids:
            return Refused("select at least one scenario", RefusalCode.INVALID)
        selected = tuple(sorted(set(scenario_ids or ())))
        async with self._uow_factory() as uow:
            row = await uow.graphs.get(self._tenant_id, graph_id, version)
            if row is None:
                return Missing(f"{graph_id}@{version} is not stored")
            if not row.scenarios:
                return Refused(f"{graph_id}@{version} has no tests", RefusalCode.NO_SCENARIOS)
            known = {
                s["id"]
                for s in row.scenarios
                if isinstance(s, dict) and isinstance(s.get("id"), str)
            }
            if missing := set(selected) - known:
                return Refused(
                    f"unknown scenario ids: {', '.join(sorted(missing))}", RefusalCode.INVALID
                )
            scenarios = _scenario_subset(row.scenarios, selected)
            diagnostics = tuple(self._checker.validate(scenarios))
            if any(d.is_error for d in diagnostics):
                return Refused(
                    f"the tests of {graph_id}@{version} are invalid",
                    RefusalCode.INVALID,
                    diagnostics,
                )
            fixtures = await collect_fixtures(uow, self._tenant_id, row.scenarios)
            checksum = candidate_checksum(
                row.spec,
                row.scenarios,
                fixtures={ref: fixture.to_json() for ref, fixture in fixtures.items()},
                scenario_ids=selected,
            )
            queued = await uow.graph_check_runs.latest_for_version(
                self._tenant_id, graph_id, version=version, candidate_checksum=checksum
            )
            if queued is not None and queued.status in (
                CheckRunStatus.PENDING,
                CheckRunStatus.RUNNING,
            ):
                return queued
            now = self._clock.now()
            run = CheckRun(
                check_id=CheckRunId(self._ids.new()),
                tenant_id=self._tenant_id,
                graph_id=graph_id,
                draft_revision=None,
                graph_version=version,
                candidate_checksum=checksum,
                status=CheckRunStatus.PENDING,
                requested_at=now,
                requested_by=actor,
                kind=CheckRunKind.GATE,
                scenario_ids=selected,
            )
            stored = (await uow.graph_check_runs.create(run)).value
            await _event(
                uow,
                self._ids,
                stored,
                GraphEventKind.CHECK_REQUESTED,
                actor=actor,
                at=now,
                graph_version=version,
                candidate_checksum=stored.candidate_checksum,
            )
            await uow.commit()
        log.info("check.requested", check_id=str(stored.check_id), graph=f"{graph_id}@{version}")
        return stored

    @property
    def configured(self) -> bool:
        """A scenario checker is configured (without one, checks are refused)."""
        return self._checker is not None

    def validate_scenarios(
        self, scenarios: Sequence[JsonValue]
    ) -> tuple[Diagnostic, ...] | Refused:
        """Syntax problems of unsaved `scenarios` (`POST /validate/scenarios`), as the check
        request would judge them; Refused without a checker."""
        if self._checker is None:
            return Refused(NOT_CONFIGURED)
        return tuple(self._checker.validate(scenarios))

    async def get(self, check_id: CheckRunId) -> CheckRun | None:
        async with self._uow_factory() as uow:
            run = await uow.graph_check_runs.get(check_id)
        return run if run is not None and run.tenant_id == self._tenant_id else None

    async def latest(self, graph_id: str) -> CheckRun | None:
        """The latest check of the draft's current content (what the publish gate reads),
        or None when there is no draft or it was never checked as it is now."""
        async with self._uow_factory() as uow:
            draft = await uow.graph_drafts.get(self._tenant_id, graph_id)
            if draft is None:
                return None
            return await uow.graph_check_runs.latest_for(
                self._tenant_id,
                graph_id,
                draft_revision=draft.revision,
                candidate_checksum=await draft_check_checksum(uow, draft),
            )


def draft_checksum(draft: GraphDraft) -> str:
    """Checksum of the saved draft without external inputs, for copied preview drafts."""
    return candidate_checksum(draft.spec, draft.scenarios)


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckTick:
    """What one `CheckRunner.run_once` did."""

    exhausted: int = 0
    """Runs finished ERROR because their attempts were used up."""
    finished: CheckRun | None = None
    """The run this tick claimed and finished."""
    abandoned: CheckRunId | None = None
    """The run this tick claimed but lost to another worker (nothing written)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class _World:
    candidate: CheckCandidate
    dependencies: tuple[PublishedGraph, ...]
    active: Mapping[str, int]
    findings: tuple[Finding, ...] = ()
    coverage: CoverageWorld | None = None


class _LeaseLostError(Exception):
    """The lease keeper saw `LeaseLost`: abandon the run."""


class _CheckCancelledError(Exception):
    """The checker's own task ended cancelled (not the worker)."""

    def __str__(self) -> str:
        return "the check was cancelled inside the checker"


class CheckRunner:
    """The `engine-worker` duty that runs queued scenario checks, one at a time."""

    def __init__(
        self,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        ids: IdGenerator,
        checker: ScenarioChecker,
        owner: str,
        lease: timedelta,
        max_attempts: int,
        pinned: Sequence[GraphRef] = (),
        extend_every_s: float | None = None,
        coverage: CoverageService | None = None,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._checker = checker
        self._coverage = coverage
        self._owner = owner
        self._lease = lease
        self._max_attempts = max_attempts
        self._pinned = tuple(pinned)
        """Graphs the conversation layer always needs (emergency, handoff settings)."""
        self._extend_every_s = extend_every_s or lease.total_seconds() / 3

    async def run(self, *, poll_interval_s: float, stop: asyncio.Event) -> None:
        """Run checks until `stop` is set: a tick, then a wait of `poll_interval_s` unless
        the tick found work. A failing tick is logged and never ends the loop."""
        log.info("check.worker.started", owner=self._owner, poll_interval_s=poll_interval_s)
        while not stop.is_set():
            busy = False
            try:
                tick = await self.run_once()
                busy = tick.finished is not None or tick.abandoned is not None
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # Infrastructure faults (database down) are retried on the next poll; a run
                # left RUNNING is reclaimed when its lease expires.
                log.warning("check.tick.failed", error=type(error).__name__, detail=str(error))
            if not busy:
                with suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=poll_interval_s)
        log.info("check.worker.stopped", owner=self._owner)

    async def run_once(self) -> CheckTick:
        exhausted = await self._finish_exhausted()
        async with self._uow_factory() as uow:
            run = await uow.graph_check_runs.claim_next(
                owner=self._owner,
                now=self._clock.now(),
                lease=self._lease,
                max_attempts=self._max_attempts,
            )
            await uow.commit()
        if run is None:
            return CheckTick(exhausted=exhausted)
        log.info(
            "check.claimed", check_id=str(run.check_id), graph=run.graph_id, attempt=run.attempts
        )
        report = await self._check(run)
        if report is None:
            return CheckTick(exhausted=exhausted, abandoned=run.check_id)
        finished = await self._finish(run, report)
        if finished is None:
            return CheckTick(exhausted=exhausted, abandoned=run.check_id)
        return CheckTick(exhausted=exhausted, finished=finished)

    async def _finish_exhausted(self) -> int:
        count = 0
        while count < MAX_EXHAUSTED_PER_TICK:
            async with self._uow_factory() as uow:
                run = await uow.graph_check_runs.claim_exhausted(
                    owner=self._owner,
                    now=self._clock.now(),
                    lease=self._lease,
                    max_attempts=self._max_attempts,
                )
                await uow.commit()
            if run is None:
                break
            message = ATTEMPTS_EXHAUSTED.format(n=run.attempts)
            if await self._finish(run, CheckReport.failure(message)) is not None:
                count += 1
        return count

    async def _check(self, run: CheckRun) -> CheckReport | None:
        """The report for `run`, or None when the lease was lost meanwhile."""
        try:
            async with self._uow_factory() as uow:
                if run.graph_version is not None:
                    world = await self._version_world(uow, run)
                    if isinstance(world, CheckReport):
                        return world
                    return await self._run_world(run, world)
                draft = await uow.graph_drafts.get(run.tenant_id, run.graph_id)
                if draft is None:
                    return CheckReport.failure(DRAFT_CHANGED)
                fixtures = await collect_fixtures(uow, draft.tenant_id, draft.scenarios)
                checksum = fixture_bound_checksum(draft, fixtures, scenario_ids=run.scenario_ids)
                if checksum != run.candidate_checksum:
                    return CheckReport.failure(DRAFT_CHANGED)
                world = await self._world(uow, run, draft, fixtures)
        except Exception as error:
            # Recorded on the run, so a fault here does not burn attempts until the run
            # ends with a misleading "attempts exhausted".
            log.error("check.world_failed", check_id=str(run.check_id), error=type(error).__name__)
            return CheckReport.failure(
                f"could not collect the check world: {type(error).__name__}: {error}"
            )
        return await self._run_world(run, world)

    async def _run_world(self, run: CheckRun, world: _World) -> CheckReport | None:
        """Run the candidate's scenarios in its world under the run's lease."""
        installed = f"{world.candidate.graph_id}@{world.candidate.install_version}"
        try:
            report = (
                await self._with_lease(
                    run,
                    lambda: self._checker.run(
                        world.candidate, world.dependencies, active=world.active
                    ),
                )
                if world.candidate.scenarios
                else CheckReport.failure("none of the selected paths can be driven")
            )
            coverage = report_coverage(world.coverage, report.to_json()) if world.coverage else None
            return replace(report, coverage=coverage, findings=(*world.findings, *report.findings))
        except _LeaseLostError:
            log.warning("check.lease_lost", check_id=str(run.check_id), owner=self._owner)
            return None
        except Exception as error:
            # A checker bug must not end the worker; the run records what broke.
            log.error(
                "check.checker_failed",
                check_id=str(run.check_id),
                error=type(error).__name__,
                detail=str(error),
            )
            return CheckReport.failure(
                f"the checker raised {type(error).__name__}: {error}", installed_as=installed
            )

    async def _with_lease(self, run: CheckRun, work: Callable[[], Awaitable[T]]) -> T:
        """Await `work()` while extending the run's lease; `_LeaseLostError` if it is lost
        (the work is cancelled). Cancelling this cancels both."""
        task = asyncio.ensure_future(work())
        keeper = asyncio.ensure_future(self._keep_lease(run.check_id))
        try:
            done, _ = await asyncio.wait({task, keeper}, return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                if task.cancelled():
                    # Cancelled from inside the check world, not by our caller (that would
                    # have raised out of `wait`): a failed check, not a stopped worker.
                    raise _CheckCancelledError
                return task.result()
            raise _LeaseLostError
        finally:
            for pending in (task, keeper):
                if not pending.done():
                    pending.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await pending

    async def _keep_lease(self, check_id: CheckRunId) -> None:
        """Extend the lease every `extend_every_s`; return only when it is lost."""
        while True:
            await asyncio.sleep(self._extend_every_s)
            try:
                async with self._uow_factory() as uow:
                    await uow.graph_check_runs.extend_lease(
                        check_id, owner=self._owner, now=self._clock.now(), lease=self._lease
                    )
                    await uow.commit()
            except (LeaseLost, NotFound):
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:
                # A missed extension is not a lost lease; the next one may succeed. If the
                # lease expires meanwhile, another worker reclaims and `finish` fences us.
                log.warning(
                    "check.lease_extend_failed",
                    check_id=str(check_id),
                    error=type(error).__name__,
                )

    async def _finish(self, run: CheckRun, report: CheckReport) -> CheckRun | None:
        """Store the verdict under our lease; None when another worker took the run."""
        now = self._clock.now()
        try:
            async with self._uow_factory() as uow:
                finished = await uow.graph_check_runs.finish(
                    run.check_id,
                    owner=self._owner,
                    status=report.status,
                    report=report.to_json(),
                    now=now,
                )
                await _event(
                    uow,
                    self._ids,
                    finished,
                    GraphEventKind.CHECK_FINISHED,
                    actor=f"worker:{self._owner}",
                    at=now,
                    status=finished.status.value,
                    draft_revision=finished.draft_revision,
                    attempts=finished.attempts,
                    error=report.error,
                )
                await uow.commit()
        except LeaseLost:
            log.warning("check.lease_lost", check_id=str(run.check_id), owner=self._owner)
            return None
        log.info(
            "check.finished",
            check_id=str(run.check_id),
            graph=run.graph_id,
            status=finished.status.value,
            error=report.error,
        )
        return finished

    async def _version_world(self, uow: UnitOfWork, run: CheckRun) -> _World | CheckReport:
        """The world of a version run: the stored version runs as itself, its own
        tests, among the live graphs, as a draft of it would but without being one."""
        version = run.graph_version
        assert version is not None
        row = await uow.graphs.get(run.tenant_id, run.graph_id, version)
        if row is None:
            return CheckReport.failure(f"{run.graph_id}@{version} is no longer stored")
        stand_in = GraphDraft(
            tenant_id=row.tenant_id,
            graph_id=row.graph_id,
            kind=row.kind,
            revision=0,
            spec=row.spec,
            created_at=row.published_at,
            created_by=row.published_by,
            updated_at=row.published_at,
            updated_by=row.published_by,
            base_version=version,
            scenarios=row.scenarios,
        )
        fixtures = await collect_fixtures(uow, row.tenant_id, row.scenarios)
        return await self._world(uow, run, stand_in, fixtures, install=version)

    async def _world(
        self,
        uow: UnitOfWork,
        run: CheckRun,
        draft: GraphDraft,
        fixtures: Mapping[str, InlineFixture],
        *,
        install: int | None = None,
    ) -> _World:
        """The candidate and the stored graphs its check world needs (`world.collect_world`):
        the live active roots without the draft's own graph id, the settings-pinned graphs
        (a root draft replaces its own), and every subgraph version they call."""
        tenant = run.tenant_id
        if install is None:
            next_version = await uow.graphs.next_version(tenant, draft.graph_id)
            install = install_version_for(draft.kind, draft.base_version, next_version)
        pointers = await live_active(uow, tenant)
        active = {graph_id: v for graph_id, v in pointers.items() if graph_id != draft.graph_id}
        collected = await collect_world(
            uow,
            tenant,
            active=active,
            pinned=[
                ref
                for ref in self._pinned
                if not (draft.kind is GraphKindName.ROOT and ref.id == draft.graph_id)
            ],
            seeds=subgraph_refs(draft.spec),
            provided={GraphRef(draft.graph_id, install)},
        )
        for ref in collected.missing:
            # The check world's loader reports the caller as broken; the checker turns that
            # into an ERROR report naming it.
            log.warning("check.dependency_missing", check_id=str(run.check_id), graph=str(ref))
        scenarios = _scenario_subset(draft.scenarios, run.scenario_ids)
        findings: tuple[Finding, ...] = ()
        coverage = None
        if run.kind is CheckRunKind.EXPLORE:
            selected = await _selected_suggestions(uow, draft, run.suggestion_ids)
            if isinstance(selected, Missing | Refused):
                raise ValueError(selected.reason)
            scenarios, findings = _explore_inputs(selected, draft)
            if self._coverage is not None:
                compiled = await self._coverage.world(uow, draft.spec)
                coverage = compiled if isinstance(compiled, CoverageWorld) else None
        candidate = CheckCandidate(
            graph_id=draft.graph_id,
            kind=draft.kind,
            base_version=draft.base_version,
            install_version=install,
            spec=draft.spec,
            scenarios=scenarios,
            fixtures=(
                await collect_fixtures(uow, tenant, scenarios)
                if run.kind is CheckRunKind.EXPLORE
                else fixtures
            ),
            follow_path=run.kind is CheckRunKind.EXPLORE,
        )
        return _World(
            candidate=candidate,
            dependencies=collected.rows,
            active=active,
            findings=findings,
            coverage=coverage,
        )


def _scenario_subset(scenarios: Sequence[JsonValue], ids: Sequence[str]) -> tuple[JsonValue, ...]:
    if not ids:
        return tuple(scenarios)
    selected = set(ids)
    return tuple(
        scenario
        for scenario in scenarios
        if isinstance(scenario, dict)
        and isinstance(scenario_id := scenario.get("id"), str)
        and scenario_id in selected
    )


async def _selected_suggestions(
    uow: UnitOfWork, draft: GraphDraft, ids: Sequence[UUID]
) -> tuple[TestSuggestion, ...] | Refused | Missing:
    selected = []
    for sid in ids:
        row = await uow.graph_test_suggestions.get(draft.tenant_id, sid)
        if row is None or row.graph_id != draft.graph_id:
            return Missing(f"no suggestion {sid} for {draft.graph_id}")
        if row.status is SuggestionStatus.DISMISSED:
            return Refused(f"suggestion {sid} is dismissed", RefusalCode.INVALID)
        selected.append(row)
    return tuple(selected)


def _explore_inputs(
    selected: Sequence[TestSuggestion],
    draft: GraphDraft,
) -> tuple[tuple[JsonValue, ...], tuple[Finding, ...]]:
    spec_checksum = candidate_checksum(draft.spec, ())
    authored = {
        scenario_id: scenario
        for scenario in draft.scenarios
        if isinstance(scenario, dict) and isinstance(scenario_id := scenario.get("id"), str)
    }
    scenarios: list[JsonValue] = []
    findings = []
    for row in selected:
        diagnosis: Diagnosis | None
        if row.spec_checksum != spec_checksum:
            title = row.scenario.get("title")
            diagnosis = diagnose(
                DiagnosisCategory.STALE_TEST,
                subject=title if isinstance(title, str) else "The generated route",
                why="The route was generated before the current draft was edited.",
            )
        else:
            diagnosis = suggestion_diagnosis(row)
        if diagnosis is not None:
            findings.append(undrivable(row.path_id, row.scenario, diagnosis.headline, diagnosis))
        else:
            scenario_id = row.scenario.get("id")
            edited = (
                authored.get(scenario_id)
                if row.status is SuggestionStatus.ACCEPTED and isinstance(scenario_id, str)
                else None
            )
            scenario = dict(row.scenario) if edited is None else dict(edited)
            planned = row.scenario.get("generated")
            if edited is not None and isinstance(planned, dict):
                metadata = edited.get("generated")
                scenario["generated"] = (
                    {**planned, **metadata} if isinstance(metadata, dict) else planned
                )
            scenarios.append(scenario)
    return tuple(scenarios), tuple(findings)


async def _event(
    uow: UnitOfWork,
    ids: IdGenerator,
    run: CheckRun,
    kind: GraphEventKind,
    *,
    actor: str,
    at: datetime,
    **details: JsonValue,
) -> None:
    await uow.graph_events.append(
        GraphEvent(
            event_id=ids.new(),
            tenant_id=run.tenant_id,
            graph_id=run.graph_id,
            kind=kind,
            actor=actor,
            at=at,
            details={"check_id": str(run.check_id), "kind": run.kind.value, **details},
        )
    )
