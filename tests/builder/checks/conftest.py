"""Scenario check tests: memory repositories, the toy graphs stored, a draft of
them, and `ScriptedChecker`, a hand-written double of the engine's own `ScenarioChecker` port
(it stands in for the simulator, never for a model)."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path

import pytest

from engine.application.builder.checks import CheckRunner, CheckService
from engine.application.builder.ports import (
    CheckCandidate,
    CheckReport,
    ScenarioReport,
    ScenarioStatus,
)
from engine.bootstrap import Container, build_check_service
from engine.domain.graph_check import CheckRun
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import GraphDraft, GraphKindName, PublishedGraph
from engine.domain.values import JsonValue
from engine.graph.diagnostics import Diagnostic, Severity
from engine.graph.linter.context import ValidationEnv
from tests.builder.conftest import import_dir

TENANT = "default"
LEASE = timedelta(minutes=15)
ACTOR = "tester"
SCENARIOS: tuple[JsonValue, ...] = (
    {"id": "T1", "title": "takes the survey", "script": [{"user": "take the survey"}]},
)

type RunBehaviour = Callable[[CheckCandidate], Awaitable[CheckReport]]


def passed(candidate: CheckCandidate) -> CheckReport:
    return CheckReport.of(
        [ScenarioReport(scenario_id="T1", title="t", status=ScenarioStatus.PASSED)],
        installed_as=f"{candidate.graph_id}@{candidate.install_version}",
    )


@dataclass
class Call:
    candidate: CheckCandidate
    dependencies: tuple[PublishedGraph, ...]
    active: dict[str, int]


@dataclass
class ScriptedChecker:
    """`validate` rejects scenarios without an `id`; `run` does what `behaviour` says."""

    behaviour: RunBehaviour | None = None
    calls: list[Call] = field(default_factory=list)
    started: asyncio.Event = field(default_factory=asyncio.Event)
    cancelled: bool = False

    def validate(self, scenarios: Sequence[JsonValue]) -> list[Diagnostic]:
        return [
            Diagnostic(
                code="SCENARIO",
                severity=Severity.ERROR,
                message="required key is missing",
                yaml_path=f"scenarios[{index}].id",
            )
            for index, scenario in enumerate(scenarios)
            if not isinstance(scenario, dict) or "id" not in scenario
        ]

    async def run(
        self,
        candidate: CheckCandidate,
        dependencies: Sequence[PublishedGraph],
        *,
        active: Mapping[str, int],
    ) -> CheckReport:
        self.calls.append(Call(candidate, tuple(dependencies), dict(active)))
        self.started.set()
        try:
            if self.behaviour is None:
                return passed(candidate)
            return await self.behaviour(candidate)
        except asyncio.CancelledError:
            self.cancelled = True
            raise


@pytest.fixture
async def stored(container: Container, toy_dir: Path, env: ValidationEnv) -> Container:
    """`toy_rating@1` (subgraph) and `toy_survey@1` (root, active) stored."""
    result = await import_dir(container, toy_dir, env, activate=True)
    assert result.ok, result.outcomes
    return container


async def stored_row(container: Container, graph_id: str, version: int = 1) -> PublishedGraph:
    async with container.uow_factory() as uow:
        row = await uow.graphs.get(TENANT, graph_id, version)
    assert row is not None
    return row


async def make_draft(
    container: Container,
    graph_id: str = "toy_survey",
    *,
    base_version: int | None = 1,
    scenarios: tuple[JsonValue, ...] = SCENARIOS,
    kind: GraphKindName | None = None,
) -> GraphDraft:
    """A draft copied from the stored `graph_id@1` spec, with `scenarios`."""
    row = await stored_row(container, graph_id)
    now = container.clock.now()
    draft = GraphDraft(
        tenant_id=TENANT,
        graph_id=graph_id,
        kind=kind or row.kind,
        revision=1,
        spec=dict(row.spec),
        created_at=now,
        created_by=ACTOR,
        updated_at=now,
        updated_by=ACTOR,
        base_version=base_version,
        scenarios=scenarios,
    )
    async with container.uow_factory() as uow:
        created = (await uow.graph_drafts.create(draft)).value
        await uow.commit()
    return created


async def save_draft(
    container: Container,
    draft: GraphDraft,
    *,
    spec: Mapping[str, JsonValue] | None = None,
    scenarios: tuple[JsonValue, ...] | None = None,
) -> GraphDraft:
    changed = replace(
        draft,
        spec=draft.spec if spec is None else spec,
        scenarios=draft.scenarios if scenarios is None else scenarios,
    )
    async with container.uow_factory() as uow:
        saved = await uow.graph_drafts.save(changed, expected_revision=draft.revision)
        await uow.commit()
    return saved


CHECK_EVENTS = frozenset({GraphEventKind.CHECK_REQUESTED, GraphEventKind.CHECK_FINISHED})


def retitled(spec: Mapping[str, JsonValue], title: str = "Changed") -> dict[str, JsonValue]:
    """`spec` with another `graph.title`: different content, same graph."""
    header = spec["graph"]
    assert isinstance(header, dict)
    return {**spec, "graph": {**header, "title": title}}


async def claimable(container: Container) -> CheckRun | None:
    """Claim the next run as another worker would (None: nothing queued)."""
    async with container.uow_factory() as uow:
        run = await uow.graph_check_runs.claim_next(
            owner="probe", now=container.clock.now(), lease=LEASE, max_attempts=3
        )
        await uow.commit()
    return run


async def events(container: Container, graph_id: str) -> list[GraphEvent]:
    async with container.uow_factory() as uow:
        page = await uow.graph_events.list_for(TENANT, graph_id, limit=50)
    return list(page.items)


async def get_run(container: Container, run: CheckRun) -> CheckRun:
    async with container.uow_factory() as uow:
        stored = await uow.graph_check_runs.get(run.check_id)
    assert stored is not None
    return stored


def service(container: Container, checker: ScriptedChecker | None) -> CheckService:
    return build_check_service(container, checker)


def runner(
    container: Container,
    checker: ScriptedChecker,
    *,
    owner: str = "worker-a",
    max_attempts: int = 3,
    extend_every_s: float | None = None,
) -> CheckRunner:
    return CheckRunner(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        checker=checker,
        owner=owner,
        lease=LEASE,
        max_attempts=max_attempts,
        extend_every_s=extend_every_s,
    )
