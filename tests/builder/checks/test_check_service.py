"""`CheckService`: queueing a scenario check of a draft."""

from engine.application.builder.checks import NOT_CONFIGURED
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.bootstrap import Container
from engine.domain.graph_check import CheckRun, CheckRunStatus, candidate_checksum
from engine.domain.graph_event import GraphEventKind
from tests.builder.checks.conftest import (
    ACTOR,
    CHECK_EVENTS,
    ScriptedChecker,
    claimable,
    events,
    make_draft,
    retitled,
    save_draft,
    service,
)


async def test_a_request_is_refused_without_a_configured_checker(stored: Container) -> None:
    await make_draft(stored)

    result = await service(stored, None).request("toy_survey", actor=ACTOR)

    assert result == Refused(NOT_CONFIGURED)


async def test_a_request_for_a_graph_without_a_draft_is_missing(stored: Container) -> None:
    result = await service(stored, ScriptedChecker()).request("toy_survey", actor=ACTOR)

    assert isinstance(result, Missing)


async def test_a_draft_without_scenarios_cannot_be_checked(stored: Container) -> None:
    """Decision 8: a publish needs at least one passing scenario."""
    await make_draft(stored, scenarios=())

    result = await service(stored, ScriptedChecker()).request("toy_survey", actor=ACTOR)

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.NO_SCENARIOS


async def test_invalid_scenario_syntax_is_refused_with_the_checkers_diagnostics(
    stored: Container,
) -> None:
    await make_draft(stored, scenarios=({"title": "no id", "script": [{"user": "hi"}]},))

    result = await service(stored, ScriptedChecker()).request("toy_survey", actor=ACTOR)

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.INVALID
    assert [d.yaml_path for d in result.diagnostics] == ["scenarios[0].id"]
    assert await claimable(stored) is None


async def test_a_request_stores_a_pending_run_of_the_raw_draft_content_and_an_event(
    stored: Container,
) -> None:
    draft = await make_draft(stored)

    run = await service(stored, ScriptedChecker()).request("toy_survey", actor=ACTOR)

    assert isinstance(run, CheckRun)
    assert run.status is CheckRunStatus.PENDING
    assert run.draft_revision == draft.revision == 1
    # The same function over the same raw values as the publish gate.
    assert run.candidate_checksum == candidate_checksum(draft.spec, draft.scenarios)
    assert (run.requested_by, run.requested_at) == (ACTOR, stored.clock.now())
    assert run.check_id.version == 7
    [event] = [e for e in await events(stored, "toy_survey") if e.kind in CHECK_EVENTS]
    assert event.kind is GraphEventKind.CHECK_REQUESTED
    assert event.actor == ACTOR
    assert event.details["check_id"] == str(run.check_id)
    assert event.details["candidate_checksum"] == run.candidate_checksum


async def test_a_second_request_while_one_is_queued_returns_the_queued_run(
    stored: Container,
) -> None:
    await make_draft(stored)
    checks = service(stored, ScriptedChecker())

    first = await checks.request("toy_survey", actor=ACTOR)
    second = await checks.request("toy_survey", actor="someone else")

    assert isinstance(first, CheckRun)
    assert second == first


async def test_latest_follows_the_drafts_current_content(stored: Container) -> None:
    draft = await make_draft(stored)
    checks = service(stored, ScriptedChecker())
    run = await checks.request("toy_survey", actor=ACTOR)
    assert isinstance(run, CheckRun)

    assert await checks.latest("toy_survey") == run
    assert await checks.get(run.check_id) == run

    await save_draft(stored, draft, spec=retitled(draft.spec))

    assert await checks.latest("toy_survey") is None
    assert await checks.get(run.check_id) == run
