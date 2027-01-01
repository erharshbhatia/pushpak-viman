"""`CheckRunner`: the worker duty that runs queued checks.

Verdicts are stored with a CHECK_FINISHED event; a changed draft, used-up attempts and a
checker that raises end ERROR; a lost lease abandons the run without writing; the loop
survives everything a checker does.
"""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from engine.application.builder.checks import (
    ATTEMPTS_EXHAUSTED,
    DRAFT_CHANGED,
    CheckRunner,
    CheckTick,
    install_version_for,
)
from engine.application.builder.ports import (
    CheckCandidate,
    CheckReport,
    ScenarioReport,
    ScenarioStatus,
)
from engine.bootstrap import (
    Container,
    build_check_service,
    build_container,
    keep_checks_running,
    load_scenario_checker,
)
from engine.domain.clock import FrozenClock
from engine.domain.graph_check import CheckRun, CheckRunStatus
from engine.domain.graph_event import GraphEventKind
from engine.domain.graph_record import GraphKindName
from engine.domain.ids import UuidV7Generator
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.settings import BuilderSettings, Settings
from tests.builder.checks.conftest import (
    ACTOR,
    CHECK_EVENTS,
    LEASE,
    ScriptedChecker,
    events,
    get_run,
    make_draft,
    retitled,
    runner,
    save_draft,
)
from tests.builder.conftest import import_dir
from tests.conftest import make_settings


async def _request(container: Container, graph_id: str = "toy_survey") -> CheckRun:
    run = await build_check_service(container, ScriptedChecker()).request(graph_id, actor=ACTOR)
    assert isinstance(run, CheckRun)
    return run


def _report(*statuses: ScenarioStatus) -> CheckReport:
    return CheckReport.of(
        [
            ScenarioReport(scenario_id=f"S{i}", title="t", status=s, failures=("why",))
            for i, s in enumerate(statuses)
        ],
        installed_as="toy_survey@2",
        duration_s=1.5,
    )


@pytest.mark.parametrize(
    ("scenarios", "expected"),
    [
        ((ScenarioStatus.PASSED, ScenarioStatus.PASSED), CheckRunStatus.PASSED),
        ((ScenarioStatus.PASSED, ScenarioStatus.FAILED), CheckRunStatus.FAILED),
        ((ScenarioStatus.PASSED, ScenarioStatus.DEFERRED), CheckRunStatus.FAILED),
        ((ScenarioStatus.FAILED, ScenarioStatus.ERROR), CheckRunStatus.ERROR),
    ],
)
async def test_the_verdict_and_report_are_stored_with_a_finished_event(
    stored: Container, scenarios: tuple[ScenarioStatus, ...], expected: CheckRunStatus
) -> None:
    await make_draft(stored)
    requested = await _request(stored)

    async def verdict(_: CheckCandidate) -> CheckReport:
        return _report(*scenarios)

    tick = await runner(stored, ScriptedChecker(verdict)).run_once()

    assert tick.finished is not None
    run = await get_run(stored, requested)
    assert run.status is expected
    assert run.finished_at == stored.clock.now()
    assert run.report is not None
    assert run.report["status"] == expected.value
    assert run.report["installed_as"] == "toy_survey@2"
    assert _scenario_statuses(run) == [s.value for s in scenarios]
    kinds = [e.kind for e in await events(stored, "toy_survey") if e.kind in CHECK_EVENTS]
    assert kinds == [GraphEventKind.CHECK_FINISHED, GraphEventKind.CHECK_REQUESTED]
    [finished] = [
        e for e in await events(stored, "toy_survey") if e.kind is GraphEventKind.CHECK_FINISHED
    ]
    assert finished.details["status"] == expected.value
    assert finished.details["check_id"] == str(run.check_id)


async def test_nothing_queued_is_a_quiet_tick(stored: Container) -> None:
    tick = await runner(stored, ScriptedChecker()).run_once()

    assert (tick.finished, tick.abandoned, tick.exhausted) == (None, None, 0)


async def test_a_draft_saved_with_other_content_after_the_request_ends_error(
    stored: Container,
) -> None:
    draft = await make_draft(stored)
    requested = await _request(stored)
    await save_draft(stored, draft, spec=retitled(draft.spec))
    checker = ScriptedChecker()

    await runner(stored, checker).run_once()

    run = await get_run(stored, requested)
    assert run.status is CheckRunStatus.ERROR
    assert run.report is not None
    assert run.report["error"] == DRAFT_CHANGED
    assert checker.calls == []


async def test_a_deleted_draft_ends_error(stored: Container) -> None:
    await make_draft(stored)
    requested = await _request(stored)
    async with stored.uow_factory() as uow:
        await uow.graph_drafts.delete("default", "toy_survey")
        await uow.commit()

    await runner(stored, ScriptedChecker()).run_once()

    run = await get_run(stored, requested)
    assert (run.status, run.report and run.report["error"]) == (CheckRunStatus.ERROR, DRAFT_CHANGED)


async def test_a_run_whose_worker_died_max_attempts_times_ends_error(
    stored: Container, frozen_clock: FrozenClock
) -> None:
    await make_draft(stored)
    requested = await _request(stored)
    async with stored.uow_factory() as uow:  # a worker claims it once, then dies
        await uow.graph_check_runs.claim_next(
            owner="dead", now=frozen_clock.now(), lease=LEASE, max_attempts=1
        )
        await uow.commit()
    frozen_clock.advance(LEASE + timedelta(seconds=1))
    checker = ScriptedChecker()

    tick = await runner(stored, checker, max_attempts=1).run_once()

    assert tick.exhausted == 1
    run = await get_run(stored, requested)
    assert run.status is CheckRunStatus.ERROR
    assert run.report is not None
    assert run.report["error"] == ATTEMPTS_EXHAUSTED.format(n=1)
    assert checker.calls == []


async def test_an_expired_run_under_the_attempt_cap_is_reclaimed_and_run(
    stored: Container, frozen_clock: FrozenClock
) -> None:
    await make_draft(stored)
    requested = await _request(stored)
    async with stored.uow_factory() as uow:
        await uow.graph_check_runs.claim_next(
            owner="dead", now=frozen_clock.now(), lease=LEASE, max_attempts=3
        )
        await uow.commit()
    frozen_clock.advance(LEASE + timedelta(seconds=1))

    tick = await runner(stored, ScriptedChecker()).run_once()

    assert tick.finished is not None
    run = await get_run(stored, requested)
    assert (run.status, run.attempts) == (CheckRunStatus.PASSED, 2)


async def test_a_checker_that_raises_ends_error_with_what_it_raised(stored: Container) -> None:
    await make_draft(stored)
    requested = await _request(stored)

    async def broken(_: CheckCandidate) -> CheckReport:
        raise RuntimeError("world on fire")

    await runner(stored, ScriptedChecker(broken)).run_once()

    run = await get_run(stored, requested)
    assert run.status is CheckRunStatus.ERROR
    assert run.report is not None
    assert run.report["error"] == "the checker raised RuntimeError: world on fire"


async def test_a_lost_lease_abandons_the_run_and_cancels_the_check(
    stored: Container, frozen_clock: FrozenClock
) -> None:
    await make_draft(stored)
    requested = await _request(stored)
    stolen = asyncio.Event()

    async def stall_then_lose(_: CheckCandidate) -> CheckReport:
        # The lease expires and another worker reclaims the run while this check stalls.
        frozen_clock.advance(LEASE + timedelta(seconds=1))
        async with stored.uow_factory() as uow:
            await uow.graph_check_runs.claim_next(
                owner="thief", now=frozen_clock.now(), lease=LEASE, max_attempts=3
            )
            await uow.commit()
        stolen.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    checker = ScriptedChecker(stall_then_lose)

    tick = await asyncio.wait_for(
        runner(stored, checker, extend_every_s=0.01).run_once(), timeout=5
    )

    assert stolen.is_set()
    assert tick.abandoned == requested.check_id
    assert tick.finished is None
    assert checker.cancelled
    run = await get_run(stored, requested)
    assert (run.status, run.lease_owner, run.report) == (CheckRunStatus.RUNNING, "thief", None)
    kinds = [e.kind for e in await events(stored, "toy_survey")]
    assert GraphEventKind.CHECK_FINISHED not in kinds


async def test_a_run_reclaimed_before_finish_is_not_overwritten(
    stored: Container, frozen_clock: FrozenClock
) -> None:
    await make_draft(stored)
    requested = await _request(stored)

    async def slow_then_report(candidate: CheckCandidate) -> CheckReport:
        frozen_clock.advance(LEASE + timedelta(seconds=1))
        async with stored.uow_factory() as uow:
            await uow.graph_check_runs.claim_next(
                owner="thief", now=frozen_clock.now(), lease=LEASE, max_attempts=3
            )
            await uow.commit()
        return _report(ScenarioStatus.PASSED)

    tick = await runner(stored, ScriptedChecker(slow_then_report), extend_every_s=60).run_once()

    assert tick.abandoned == requested.check_id
    run = await get_run(stored, requested)
    assert (run.status, run.lease_owner) == (CheckRunStatus.RUNNING, "thief")


async def test_the_lease_is_extended_while_a_long_check_runs(
    stored: Container, frozen_clock: FrozenClock
) -> None:
    await make_draft(stored)
    requested = await _request(stored)
    extended = asyncio.Event()

    async def long_check(_candidate: CheckCandidate) -> CheckReport:
        claimed_until = (await get_run(stored, requested)).lease_expires_at
        frozen_clock.advance(timedelta(minutes=10))
        for _ in range(200):
            await asyncio.sleep(0.01)
            if (await get_run(stored, requested)).lease_expires_at != claimed_until:
                extended.set()
                break
        return _report(ScenarioStatus.PASSED)

    await runner(stored, ScriptedChecker(long_check), extend_every_s=0.01).run_once()

    assert extended.is_set()
    run = await get_run(stored, requested)
    assert run.status is CheckRunStatus.PASSED


async def test_the_worker_loop_survives_a_failing_tick_and_keeps_running_checks(
    stored: Container,
) -> None:
    await make_draft(stored)
    requested = await _request(stored)
    stop = asyncio.Event()
    calls = 0

    class FlakyRunner(CheckRunner):
        async def run_once(self) -> CheckTick:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ConnectionError("database went away")
            tick = await super().run_once()
            if tick.finished is not None:
                stop.set()
            return tick

    flaky = FlakyRunner(
        uow_factory=stored.uow_factory,
        clock=stored.clock,
        ids=stored.ids,
        checker=ScriptedChecker(),
        owner="worker-a",
        lease=LEASE,
        max_attempts=3,
    )

    await asyncio.wait_for(flaky.run(poll_interval_s=0.01, stop=stop), timeout=5)

    assert calls >= 2
    assert (await get_run(stored, requested)).status is CheckRunStatus.PASSED


async def test_a_root_candidate_runs_as_the_next_version_with_the_live_catalog(
    stored: Container,
) -> None:
    await make_draft(stored)
    await _request(stored)
    checker = ScriptedChecker()

    await runner(stored, checker).run_once()

    [call] = checker.calls
    assert call.candidate.graph_id == "toy_survey"
    assert (call.candidate.kind, call.candidate.install_version) == (GraphKindName.ROOT, 2)
    assert call.candidate.scenarios == (await get_run_draft_scenarios(stored))
    # The candidate replaces its own active version; the subgraph it calls is copied.
    assert call.active == {}
    assert [f"{d.graph_id}@{d.version}" for d in call.dependencies] == ["toy_rating@1"]


async def test_a_subgraph_candidate_stands_in_for_its_base_version_under_its_callers(
    stored: Container,
) -> None:
    await make_draft(stored, "toy_rating", base_version=1)
    await _request(stored, "toy_rating")
    checker = ScriptedChecker()

    await runner(stored, checker).run_once()

    [call] = checker.calls
    assert (call.candidate.kind, call.candidate.install_version) == (GraphKindName.SUBGRAPH, 1)
    assert call.active == {"toy_survey": 1}
    # The caller that pins toy_rating@1 is in the world; the stored toy_rating@1 is not.
    assert [f"{d.graph_id}@{d.version}" for d in call.dependencies] == ["toy_survey@1"]


def test_install_version_rule() -> None:
    assert install_version_for(GraphKindName.ROOT, 1, next_version=4) == 4
    assert install_version_for(GraphKindName.ROOT, None, next_version=1) == 1
    assert install_version_for(GraphKindName.SUBGRAPH, 2, next_version=4) == 2
    assert install_version_for(GraphKindName.SUBGRAPH, None, next_version=3) == 3


def test_no_checker_is_loaded_when_none_is_configured() -> None:
    assert load_scenario_checker(make_settings()) is None


def test_the_configured_checker_factory_is_called_with_the_settings() -> None:
    settings = make_settings().model_copy(
        update={"builder": BuilderSettings(scenario_checker=f"{__name__}:checker_factory")}
    )

    checker = load_scenario_checker(settings)

    assert isinstance(checker, ScriptedChecker)
    assert [settings] == FACTORY_CALLS


def test_a_malformed_checker_name_is_a_configuration_error() -> None:
    settings = make_settings().model_copy(
        update={"builder": BuilderSettings(scenario_checker="no_colon_here")}
    )

    with pytest.raises(ValueError, match=r"package\.module:function"):
        load_scenario_checker(settings)


FACTORY_CALLS: list[Settings] = []


def checker_factory(settings: Settings) -> ScriptedChecker:
    FACTORY_CALLS.append(settings)
    return ScriptedChecker()


def _scenario_statuses(run: CheckRun) -> list[str]:
    assert run.report is not None
    scenarios = run.report["scenarios"]
    assert isinstance(scenarios, list)
    statuses = [s["status"] for s in scenarios if isinstance(s, dict)]
    return [s for s in statuses if isinstance(s, str)]


async def get_run_draft_scenarios(container: Container) -> tuple[JsonValue, ...]:
    async with container.uow_factory() as uow:
        draft = await uow.graph_drafts.get("default", "toy_survey")
    assert draft is not None
    return draft.scenarios


async def test_the_worker_runs_queued_checks_in_the_background(
    frozen_clock: FrozenClock, toy_dir: Path, env: ValidationEnv, seeded_ids: UuidV7Generator
) -> None:
    settings = make_settings().model_copy(
        update={
            "builder": BuilderSettings(
                scenario_checker=f"{__name__}:checker_factory", check_poll_s=0.01
            )
        }
    )
    container = build_container(
        settings, clock=frozen_clock, ids=seeded_ids, persistence="memory", configure_logs=False
    )
    try:
        assert (await import_dir(container, toy_dir, env)).ok
        await make_draft(container)
        async with keep_checks_running(container) as running:
            assert running is not None
            requested = await _request(container)
            await until_status(container, requested, CheckRunStatus.PASSED)
    finally:
        await container.aclose()


async def test_no_worker_duty_runs_without_a_configured_checker(stored: Container) -> None:
    async with keep_checks_running(stored) as running:
        assert running is None


async def until_status(container: Container, run: CheckRun, status: CheckRunStatus) -> None:
    for _ in range(300):
        if (await get_run(container, run)).status is status:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"check never reached {status}")


async def test_a_check_cancelled_inside_the_checker_ends_error_and_the_loop_lives(
    stored: Container,
) -> None:
    await make_draft(stored)
    requested = await _request(stored)

    async def cancelled_inside(_: CheckCandidate) -> CheckReport:
        raise asyncio.CancelledError

    tick = await runner(stored, ScriptedChecker(cancelled_inside)).run_once()

    assert tick.finished is not None
    run = await get_run(stored, requested)
    assert run.status is CheckRunStatus.ERROR
    assert run.report is not None
    assert "cancelled inside the checker" in str(run.report["error"])


async def test_a_pinned_root_candidate_replaces_its_pinned_version(stored: Container) -> None:
    """A draft of a root the conversation layer pins (emergency, handoff) must not bring the
    stored pinned version along; the checker pins the candidate instead."""
    await make_draft(stored)
    await _request(stored)
    checker = ScriptedChecker()
    pinned = CheckRunner(
        uow_factory=stored.uow_factory,
        clock=stored.clock,
        ids=stored.ids,
        checker=checker,
        owner="worker-a",
        lease=LEASE,
        max_attempts=3,
        pinned=[GraphRef("toy_survey", 1), GraphRef("toy_rating", 1)],
    )

    await pinned.run_once()

    [call] = checker.calls
    assert [f"{d.graph_id}@{d.version}" for d in call.dependencies] == ["toy_rating@1"]


async def test_a_fault_collecting_the_world_ends_error_instead_of_burning_attempts(
    stored: Container,
) -> None:
    draft = await make_draft(stored)
    requested = await _request(stored)

    class BrokenWorld(CheckRunner):
        async def _world(self, uow: object, run: object, draft: object) -> object:  # type: ignore[override]
            raise ValueError("unreadable stored spec")

    broken = BrokenWorld(
        uow_factory=stored.uow_factory,
        clock=stored.clock,
        ids=stored.ids,
        checker=ScriptedChecker(),
        owner="worker-a",
        lease=LEASE,
        max_attempts=3,
    )

    await broken.run_once()

    run = await get_run(stored, requested)
    assert run.status is CheckRunStatus.ERROR
    assert run.report is not None
    assert str(run.report["error"]).startswith("could not collect the check world")
    assert draft.revision == run.draft_revision
