"""A scenario check end to end on the repository's own graphs: `graphs/` is imported into a
memory store, a draft is made from a stored version, `CheckService` queues its check, and one
`CheckRunner` tick runs it through the simulator's checker. Buttons only: no model."""

import json
from collections.abc import AsyncIterator

import pytest

from connectors_gpucloud.extension import install as install_gpucloud
from engine.application.builder.importing import plan_import
from engine.bootstrap import (
    Container,
    build_check_runner,
    build_check_service,
    build_container,
    build_graph_importer,
    build_graph_validation_env,
)
from engine.domain.clock import FrozenClock
from engine.domain.graph_check import CheckRun, CheckRunStatus
from engine.domain.graph_record import GraphDraft
from engine.domain.ids import UuidV7Generator
from engine.settings import ModelSettings
from simulator.checker import SimulatorScenarioChecker
from tests.conftest import REPO_ROOT, make_settings

ACTOR = "check-test"


@pytest.fixture
async def seeded(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[Container]:
    container = build_container(
        make_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    env = build_graph_validation_env(extension_hooks=[install_gpucloud])
    plan = plan_import(REPO_ROOT / "graphs", env)
    result = await build_graph_importer(container).apply(plan, actor=ACTOR, activate=True)
    assert result.ok, result.outcomes
    try:
        yield container
    finally:
        await container.aclose()


async def _check_draft(
    container: Container, graph_id: str, old: str = "", new: str = ""
) -> CheckRun:
    """Check a draft of `graph_id@1` with the text `old` replaced by `new`."""
    async with container.uow_factory() as uow:
        row = await uow.graphs.get("default", graph_id, 1)
        assert row is not None
        text = json.dumps(row.spec, ensure_ascii=False)
        assert old in text
        now = container.clock.now()
        await uow.graph_drafts.create(
            GraphDraft(
                tenant_id="default",
                graph_id=graph_id,
                kind=row.kind,
                revision=1,
                spec=json.loads(text.replace(old, new)) if old else dict(row.spec),
                created_at=now,
                created_by=ACTOR,
                updated_at=now,
                updated_by=ACTOR,
                base_version=1,
                scenarios=row.scenarios,
            )
        )
        await uow.commit()
    checker = SimulatorScenarioChecker(models=ModelSettings(google_api_key=None))
    requested = await build_check_service(container, checker).request(graph_id, actor=ACTOR)
    assert isinstance(requested, CheckRun), requested
    tick = await build_check_runner(container, checker, owner=ACTOR).run_once()
    assert tick.finished is not None, tick
    return tick.finished


async def test_a_draft_as_stored_passes(seeded: Container) -> None:
    run = await _check_draft(seeded, "restart_instance")

    assert run.status is CheckRunStatus.PASSED, run.report
    assert run.report is not None
    assert run.report["installed_as"] == "restart_instance@2"


async def test_a_draft_with_a_changed_message_fails_its_scenario(seeded: Container) -> None:
    run = await _check_draft(seeded, "perform_restart", "has restarted", "is back")

    assert run.status is CheckRunStatus.FAILED, run.report
    assert "has restarted" in json.dumps(run.report)
