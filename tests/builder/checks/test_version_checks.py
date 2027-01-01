"""Runs of a published version's own tests: the version runs as itself among the
live graphs, nothing is drafted, and the run never counts for a publish."""

from dataclasses import replace

from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.bootstrap import Container, build_check_service
from engine.domain.graph_check import CheckRun, CheckRunStatus
from engine.domain.graph_event import GraphEventKind
from engine.domain.graph_record import GraphKindName
from tests.builder.checks.conftest import (
    ACTOR,
    SCENARIOS,
    TENANT,
    ScriptedChecker,
    events,
    get_run,
    make_draft,
    runner,
    stored_row,
)


async def publish_with_tests(container: Container, graph_id: str = "toy_survey") -> int:
    """`graph_id@2`: version 1's content, with `SCENARIOS` as its tests."""
    row = await stored_row(container, graph_id)
    async with container.uow_factory() as uow:
        await uow.graphs.publish(replace(row, version=2, scenarios=SCENARIOS, checksum="v2"))
        await uow.commit()
    return 2


async def test_a_versions_tests_are_queued_against_the_version_not_a_draft(
    stored: Container,
) -> None:
    version = await publish_with_tests(stored)
    service = build_check_service(stored, ScriptedChecker())

    run = await service.request_version("toy_survey", version, actor=ACTOR)

    assert isinstance(run, CheckRun)
    assert (run.draft_revision, run.graph_version, run.status) == (None, 2, CheckRunStatus.PENDING)
    assert await service.request_version("toy_survey", version, actor=ACTOR) == run
    async with stored.uow_factory() as uow:
        assert await uow.graph_drafts.get(TENANT, "toy_survey") is None
    [requested] = [
        e for e in await events(stored, "toy_survey") if e.kind is GraphEventKind.CHECK_REQUESTED
    ]
    assert requested.details["graph_version"] == 2


async def test_the_version_runs_as_itself_with_its_own_tests(stored: Container) -> None:
    version = await publish_with_tests(stored)
    run = await build_check_service(stored, ScriptedChecker()).request_version(
        "toy_survey", version, actor=ACTOR
    )
    assert isinstance(run, CheckRun)
    checker = ScriptedChecker()

    await runner(stored, checker).run_once()

    [call] = checker.calls
    assert (call.candidate.kind, call.candidate.install_version) == (GraphKindName.ROOT, 2)
    assert call.candidate.scenarios == SCENARIOS
    # Like a draft of it: its own graph id is the candidate's; the subgraph it calls is copied.
    assert call.active == {}
    assert [f"{d.graph_id}@{d.version}" for d in call.dependencies] == ["toy_rating@1"]
    assert (await get_run(stored, run)).status is CheckRunStatus.PASSED


async def test_a_version_run_never_counts_for_a_publish(stored: Container) -> None:
    version = await publish_with_tests(stored)
    await make_draft(stored, scenarios=SCENARIOS)
    service = build_check_service(stored, ScriptedChecker())
    run = await service.request_version("toy_survey", version, actor=ACTOR)
    assert isinstance(run, CheckRun)
    await runner(stored, ScriptedChecker()).run_once()

    assert await service.latest("toy_survey") is None


async def test_refusals_unknown_version_no_tests_unknown_test(stored: Container) -> None:
    service = build_check_service(stored, ScriptedChecker())
    version = await publish_with_tests(stored)

    assert isinstance(await service.request_version("toy_survey", 9, actor=ACTOR), Missing)
    no_tests = await service.request_version("toy_survey", 1, actor=ACTOR)
    assert isinstance(no_tests, Refused)
    assert no_tests.code is RefusalCode.NO_SCENARIOS
    unknown = await service.request_version("toy_survey", version, actor=ACTOR, scenario_ids=["X"])
    assert isinstance(unknown, Refused)
    assert unknown.code is RefusalCode.INVALID


async def test_one_test_of_a_version_runs_alone(stored: Container) -> None:
    version = await publish_with_tests(stored)
    run = await build_check_service(stored, ScriptedChecker()).request_version(
        "toy_survey", version, actor=ACTOR, scenario_ids=["T1"]
    )
    assert isinstance(run, CheckRun)
    assert run.scenario_ids == ("T1",)
