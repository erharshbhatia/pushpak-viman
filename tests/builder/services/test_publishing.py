"""`PublishService`: the gate (validation, scenarios, a PASSED check of exactly this
revision and content), then `graph_id@next` in one unit of work serialized on the draft
(decisions 6 and 8)."""

import asyncio
from dataclasses import replace
from types import TracebackType
from typing import Self, cast

from engine.application.builder.publishing import Published, PublishService
from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.domain.graph_check import CheckRunStatus
from engine.domain.graph_event import GraphEventKind
from engine.domain.graph_record import GraphDraft, GraphKindName, GraphStatus, PublishedGraph
from engine.graph.compiled import GraphRef
from engine.graph.tools import TargetEnvironment
from engine.persistence.ports.graph import GraphRepository
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from tests.builder.services.conftest import ACTOR, TENANT, Builder, draft_of, with_scenarios

LOCAL = TargetEnvironment.LOCAL


async def _publish(
    builder: Builder, draft: GraphDraft, *, activate: bool = False
) -> Published | Refused | Conflict | Missing:
    return await builder.publishing.publish(
        draft.graph_id,
        expected_revision=draft.revision,
        target=LOCAL,
        activate=activate,
        actor=ACTOR,
    )


async def _stored(builder: Builder, graph_id: str, version: int) -> PublishedGraph | None:
    async with builder.uow_factory() as uow:
        return await uow.graphs.get(TENANT, graph_id, version)


def _refusal(result: object) -> RefusalCode:
    assert isinstance(result, Refused), result
    return result.code


async def test_a_gated_draft_is_published_as_the_next_version_and_the_draft_is_gone(
    seeded: Builder,
) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    check = await seeded.check(draft)

    result = await _publish(seeded, draft)

    assert isinstance(result, Published), result
    assert (result.ref, result.version, result.activated) == ("toy_survey@2", 2, False)
    row = await _stored(seeded, "toy_survey", 2)
    assert row is not None
    assert row.status is GraphStatus.PUBLISHED
    assert row.published_by == ACTOR
    assert row.checksum == result.checksum
    header = row.spec["graph"]
    assert isinstance(header, dict)
    assert header["version"] == 2
    assert row.scenarios == draft.scenarios
    assert await seeded.drafts.get("toy_survey") is None
    async with seeded.uow_factory() as uow:
        pointer = await uow.active_graphs.get(TENANT, "toy_survey")
        events = (await uow.graph_events.list_for(TENANT, "toy_survey", limit=10)).items
    assert pointer is not None
    assert pointer.version == 1  # not activated
    published = events[0]
    assert published.kind is GraphEventKind.PUBLISHED
    assert published.version == 2
    assert published.details["check_id"] == str(check.check_id)
    assert published.details["draft_revision"] == draft.revision
    assert published.details["base_version"] == 1


async def test_the_published_version_loads_into_the_registry(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(draft)
    assert isinstance(await _publish(seeded, draft), Published)

    report = await seeded.loader.load()

    assert report.added == ("toy_survey@2",)
    assert report.broken == ()


async def test_layout_is_stored_with_the_version(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    saved = await seeded.drafts.save(
        "toy_survey",
        spec=draft.spec,
        layout={"nodes": {"greet": {"x": 1, "y": 2}}},
        scenarios=draft.scenarios,
        expected_revision=draft.revision,
        actor=ACTOR,
    )
    assert isinstance(saved, GraphDraft)
    await seeded.check(saved)

    assert isinstance(await _publish(seeded, saved), Published)

    row = await _stored(seeded, "toy_survey", 2)
    assert row is not None
    assert row.layout == {"nodes": {"greet": {"x": 1, "y": 2}}}


async def test_an_invalid_draft_is_refused_with_its_diagnostics(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    nodes = draft.spec["nodes"]
    assert isinstance(nodes, dict)
    broken = await seeded.drafts.save(
        "toy_survey",
        spec={**draft.spec, "entry": "nowhere"},
        layout=None,
        scenarios=draft.scenarios,
        expected_revision=draft.revision,
        actor=ACTOR,
    )
    assert isinstance(broken, GraphDraft)
    await seeded.check(broken)

    result = await _publish(seeded, broken)

    assert _refusal(result) is RefusalCode.INVALID
    assert isinstance(result, Refused)
    assert any(d.yaml_path == "entry" for d in result.diagnostics)
    assert await _stored(seeded, "toy_survey", 2) is None
    assert seeded.notifier.calls == 0


async def test_a_draft_without_scenarios_is_refused(seeded: Builder) -> None:
    created = await seeded.drafts.create(
        "toy_rating", kind=GraphKindName.SUBGRAPH, from_version=1, actor=ACTOR
    )
    assert isinstance(created, GraphDraft)
    assert created.scenarios == ()
    await seeded.check(created)

    assert _refusal(await _publish(seeded, created)) is RefusalCode.NO_SCENARIOS


async def test_publish_needs_a_passed_check_of_this_revision(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)

    assert _refusal(await _publish(seeded, draft)) is RefusalCode.CHECK_MISSING
    await seeded.check(draft, CheckRunStatus.PENDING)
    assert _refusal(await _publish(seeded, draft)) is RefusalCode.CHECK_PENDING
    await seeded.check(draft, CheckRunStatus.RUNNING)
    assert _refusal(await _publish(seeded, draft)) is RefusalCode.CHECK_PENDING
    await seeded.check(draft, CheckRunStatus.FAILED)
    assert _refusal(await _publish(seeded, draft)) is RefusalCode.CHECK_FAILED
    await seeded.check(draft, CheckRunStatus.ERROR)
    assert _refusal(await _publish(seeded, draft)) is RefusalCode.CHECK_FAILED
    await seeded.check(draft, CheckRunStatus.PASSED)
    assert isinstance(await _publish(seeded, draft), Published)


async def test_a_save_after_the_check_makes_it_stale(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(draft)
    saved = await with_scenarios(seeded, draft)  # same content, new revision

    assert _refusal(await _publish(seeded, saved)) is RefusalCode.CHECK_MISSING


async def test_a_check_of_other_content_under_the_same_revision_does_not_count(
    seeded: Builder,
) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    other = replace(draft, scenarios=({"id": "OTHER", "script": []},))
    await seeded.check(other)

    assert _refusal(await _publish(seeded, draft)) is RefusalCode.CHECK_MISSING


async def test_a_revision_mismatch_or_a_missing_draft_is_not_published(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(draft)

    stale = await seeded.publishing.publish(
        "toy_survey",
        expected_revision=draft.revision - 1,
        target=LOCAL,
        activate=False,
        actor=ACTOR,
    )
    missing = await seeded.publishing.publish(
        "ghost", expected_revision=1, target=LOCAL, activate=False, actor=ACTOR
    )

    assert isinstance(stale, Conflict)
    assert isinstance(missing, Missing)


async def test_version_numbers_are_never_reused_after_a_retire(seeded: Builder) -> None:
    first = await draft_of(seeded, "toy_rating", 1)
    await seeded.check(first)
    assert isinstance(await _publish(seeded, first), Published)  # toy_rating@2
    retired = await seeded.lifecycle.retire(GraphRef("toy_rating", 2), actor=ACTOR)
    assert not isinstance(retired, Refused)

    second = await draft_of(seeded, "toy_rating", 1)
    await seeded.check(second)
    result = await _publish(seeded, second)

    assert isinstance(result, Published)
    assert result.ref == "toy_rating@3"


async def test_activate_on_publish_moves_the_pointer_of_a_root_graph(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(draft)

    result = await _publish(seeded, draft, activate=True)

    assert isinstance(result, Published)
    assert result.activated
    assert result.previous_active == 1
    async with seeded.uow_factory() as uow:
        pointer = await uow.active_graphs.get(TENANT, "toy_survey")
        kinds = [
            e.kind for e in (await uow.graph_events.list_for(TENANT, "toy_survey", limit=3)).items
        ]
    assert pointer is not None
    assert pointer.version == 2
    assert kinds[:2] == [GraphEventKind.ACTIVATED, GraphEventKind.PUBLISHED]
    await seeded.loader.load()
    assert seeded.registry.active("toy_survey") == GraphRef("toy_survey", 2)


async def test_activate_on_publish_is_refused_for_a_subgraph(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_rating", 1)
    await seeded.check(draft)

    result = await _publish(seeded, draft, activate=True)

    assert _refusal(result) is RefusalCode.NOT_ACTIVATABLE
    assert await seeded.drafts.get("toy_rating") is not None  # nothing changed


async def test_every_process_is_told_only_after_the_commit(seeded: Builder) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(draft)

    async def committed() -> object:
        return await _stored(seeded, "toy_survey", 2)

    seeded.notifier.probe = committed
    refused = await seeded.publishing.publish(
        "toy_survey", expected_revision=1, target=LOCAL, activate=False, actor=ACTOR
    )
    assert isinstance(refused, Conflict)
    assert seeded.notifier.calls == 0

    assert isinstance(await _publish(seeded, draft), Published)

    assert seeded.notifier.calls == 1
    assert isinstance(seeded.notifier.seen[0], PublishedGraph)  # visible when announced


async def test_two_publishers_of_one_draft_give_one_version_and_one_conflict(
    seeded: Builder,
) -> None:
    draft = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(draft)
    paused = _PausingFactory(seeded.uow_factory)
    first = asyncio.create_task(_publish_with(seeded.publisher(paused), draft))
    await paused.reached.wait()  # the first publisher deleted the draft, not yet committed

    second = await _publish(seeded, draft)
    paused.release.set()
    first_result = await first

    # The second publisher passed the gate (the first had not committed) but its first write,
    # the draft delete, met the first publisher's claim on the draft: it published nothing.
    assert isinstance(second, Conflict)
    assert isinstance(first_result, Published)
    assert first_result.ref == "toy_survey@2"
    assert await _stored(seeded, "toy_survey", 2) is not None
    assert await _stored(seeded, "toy_survey", 3) is None
    assert seeded.notifier.calls == 1


async def _publish_with(
    service: PublishService, draft: GraphDraft
) -> Published | Refused | Conflict | Missing:
    return await service.publish(
        draft.graph_id,
        expected_revision=draft.revision,
        target=LOCAL,
        activate=False,
        actor=ACTOR,
    )


class _PausingGraphs:
    """`GraphRepository` whose second `next_version` (the one after the draft delete, in the
    publish unit of work) waits until released."""

    def __init__(self, inner: GraphRepository, owner: "_PausingFactory") -> None:
        self._inner = inner
        self._owner = owner

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def next_version(self, tenant_id: str, graph_id: str) -> int:
        self._owner.next_version_calls += 1
        if self._owner.next_version_calls == 2:
            self._owner.reached.set()
            await self._owner.release.wait()
        return await self._inner.next_version(tenant_id, graph_id)


class _PausingUnitOfWork:
    def __init__(self, inner: UnitOfWork, owner: "_PausingFactory") -> None:
        self._inner = inner
        self._owner = owner

    async def __aenter__(self) -> Self:
        await self._inner.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._inner.__aexit__(exc_type, exc, tb)

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    @property
    def graphs(self) -> GraphRepository:
        return cast(GraphRepository, _PausingGraphs(self._inner.graphs, self._owner))


class _PausingFactory:
    def __init__(self, inner: UnitOfWorkFactory) -> None:
        self._inner = inner
        self.next_version_calls = 0
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    def __call__(self) -> UnitOfWork:
        return cast(UnitOfWork, _PausingUnitOfWork(self._inner(), self))
