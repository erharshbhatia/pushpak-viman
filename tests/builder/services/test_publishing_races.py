"""Publishing and activation under races and clashes.

- the active roots' intents stay distinct whatever path moves a pointer, judged from the
  database under the tenant's activation lock (the probe that froze routing);
- a stale publisher never deletes or publishes a newer draft that reached the same revision;
- a refusal in the write unit of work leaves the draft and stores nothing.
"""

import asyncio
from datetime import timedelta
from types import TracebackType
from typing import Self, cast

from engine.application.builder.lifecycle import Activated, GraphLifecycle
from engine.application.builder.publishing import Published
from engine.application.builder.results import Conflict, RefusalCode, Refused
from engine.domain.clock import FrozenClock
from engine.domain.graph_record import GraphDraft, GraphKindName
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.tools import TargetEnvironment
from engine.persistence.ports.graph_active import ActiveGraphRepository
from engine.persistence.ports.graph_draft import GraphDraftRepository
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from tests.builder.services.conftest import (
    ACTOR,
    SCENARIOS,
    TENANT,
    Builder,
    draft_of,
)

LOCAL = TargetEnvironment.LOCAL


async def _root_draft(builder: Builder, graph_id: str, intents: list[str]) -> GraphDraft:
    """A new root draft of `graph_id` declaring `intents`, saved with scenarios and checked."""
    created = await builder.drafts.create(graph_id, kind=GraphKindName.ROOT, actor=ACTOR)
    assert isinstance(created, GraphDraft), created
    spec: dict[str, JsonValue] = {
        **created.spec,
        "intents": [
            {"id": i, "description": f"{graph_id} {i}", "examples": {"en": [i]}} for i in intents
        ],
    }
    saved = await builder.drafts.save(
        graph_id,
        spec=spec,
        layout=None,
        scenarios=SCENARIOS,
        expected_revision=created.revision,
        actor=ACTOR,
    )
    assert isinstance(saved, GraphDraft), saved
    await builder.check(saved)
    return saved


async def _publish(builder: Builder, draft: GraphDraft, *, activate: bool) -> object:
    return await builder.publishing.publish(
        draft.graph_id,
        expected_revision=draft.revision,
        target=LOCAL,
        activate=activate,
        actor=ACTOR,
    )


async def _active(builder: Builder) -> dict[str, int]:
    async with builder.uow_factory() as uow:
        page = await uow.active_graphs.list_active(TENANT, limit=100)
    return {p.graph_id: p.version for p in page.items}


async def test_the_probe_that_froze_routing_is_refused_at_activation(seeded: Builder) -> None:
    """publish other@1 (intent `shared`, not active) → publish toy_survey@2 adding `shared`
    with activation → activating other@1 must be refused."""
    other = await _root_draft(seeded, "other", ["shared"])
    assert isinstance(await _publish(seeded, other, activate=False), Published)
    survey = await draft_of(seeded, "toy_survey", 1)
    spec = dict(survey.spec)
    intents = spec["intents"]
    assert isinstance(intents, list)
    spec["intents"] = [
        *intents,
        {"id": "shared", "description": "the same intent", "examples": {"en": ["shared"]}},
    ]
    saved = await seeded.drafts.save(
        "toy_survey",
        spec=spec,
        layout=None,
        scenarios=SCENARIOS,
        expected_revision=survey.revision,
        actor=ACTOR,
    )
    assert isinstance(saved, GraphDraft)
    await seeded.check(saved)
    assert isinstance(await _publish(seeded, saved, activate=True), Published)

    refused = await seeded.lifecycle.activate(GraphRef("other", 1), actor=ACTOR)

    assert isinstance(refused, Refused)
    assert refused.code is RefusalCode.INTENT_CLASH
    assert await _active(seeded) == {"toy_survey": 2}


async def test_publish_with_activation_is_refused_while_another_root_serves_the_intent(
    seeded: Builder,
) -> None:
    draft = await _root_draft(seeded, "other", ["toy_survey"])

    refused = await _publish(seeded, draft, activate=True)
    published = await _publish(seeded, draft, activate=False)

    assert isinstance(refused, Refused)
    assert refused.code is RefusalCode.INTENT_CLASH
    assert isinstance(published, Published)  # B002 only warns without activation
    assert any(w.code == "B002" for w in published.warnings)
    assert await _active(seeded) == {"toy_survey": 1}


async def test_concurrent_activations_of_one_tenant_are_serialized(seeded: Builder) -> None:
    for graph_id in ("left", "right"):
        draft = await _root_draft(seeded, graph_id, ["shared"])
        assert isinstance(await _publish(seeded, draft, activate=False), Published)
    paused = _PausingFactory(seeded.uow_factory, pause_on="set")
    first = asyncio.create_task(
        _lifecycle(seeded, paused).activate(GraphRef("left", 1), actor=ACTOR)
    )
    await paused.reached.wait()  # holds the activation lock, pointer not committed yet

    second = await seeded.lifecycle.activate(GraphRef("right", 1), actor=ACTOR)
    paused.release.set()
    first_result = await first

    assert isinstance(first_result, Activated)
    assert isinstance(second, Refused)  # Postgres would wait, then see `left` and refuse
    assert await _active(seeded) == {"left": 1, "toy_survey": 1}
    again = await seeded.lifecycle.activate(GraphRef("right", 1), actor=ACTOR)
    assert isinstance(again, Refused)
    assert again.code is RefusalCode.INTENT_CLASH


async def test_a_stale_publisher_never_deletes_a_newer_draft_at_the_same_revision(
    seeded: Builder,
) -> None:
    """ABA: revisions restart at 1, so a publisher gated on the old draft's revision could
    otherwise delete the new draft and publish the old content again."""
    old = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(old)
    paused = _PausingFactory(seeded.uow_factory, pause_on="delete")
    stale = asyncio.create_task(
        seeded.publisher(paused).publish(
            "toy_survey",
            expected_revision=old.revision,
            target=LOCAL,
            activate=False,
            actor=ACTOR,
        )
    )
    await paused.reached.wait()  # gated on `old`, its write unit of work not started
    assert isinstance(await _publish(seeded, old, activate=False), Published)  # toy_survey@2
    clock = seeded.container.clock
    assert isinstance(clock, FrozenClock)
    clock.advance(timedelta(minutes=1))
    await seeded.loader.load()
    newer = await draft_of(seeded, "toy_survey", 2)
    assert newer.revision == old.revision

    paused.release.set()
    result = await stale

    assert isinstance(result, Conflict)
    kept = await seeded.drafts.get("toy_survey")
    assert kept is not None
    assert kept.created_at == newer.created_at
    async with seeded.uow_factory() as uow:
        assert await uow.graphs.get(TENANT, "toy_survey", 3) is None


async def test_a_refusal_in_the_write_unit_of_work_keeps_the_draft_and_stores_nothing(
    seeded: Builder,
) -> None:
    """Store-phase re-validation: the subgraph was retired between the gate and the write."""
    draft = await draft_of(seeded, "toy_survey", 1)
    await seeded.check(draft)
    paused = _PausingFactory(seeded.uow_factory, pause_on="delete")
    publishing = asyncio.create_task(
        seeded.publisher(paused).publish(
            "toy_survey",
            expected_revision=draft.revision,
            target=LOCAL,
            activate=False,
            actor=ACTOR,
        )
    )
    await paused.reached.wait()
    await seeded.lifecycle.retire(GraphRef("toy_rating", 1), actor=ACTOR)
    paused.release.set()

    result = await publishing

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.INVALID
    assert any(d.code == "B003" for d in result.diagnostics)
    kept = await seeded.drafts.get("toy_survey")
    assert kept is not None
    assert kept.revision == draft.revision
    async with seeded.uow_factory() as uow:
        assert await uow.graphs.get(TENANT, "toy_survey", 2) is None


def _lifecycle(builder: Builder, uow_factory: UnitOfWorkFactory) -> GraphLifecycle:
    return GraphLifecycle(
        uow_factory=uow_factory,
        clock=builder.container.clock,
        ids=builder.container.ids,
        notifier=builder.notifier,
        tenant_id=TENANT,
    )


class _Pausing:
    """Wraps a repository; the first call of `method` waits until released."""

    def __init__(self, inner: object, owner: "_PausingFactory", method: str) -> None:
        self._inner = inner
        self._owner = owner
        self._method = method

    def __getattr__(self, name: str) -> object:
        attribute = getattr(self._inner, name)
        if name != self._method or self._owner.reached.is_set():
            return attribute

        async def paused(*args: object, **kwargs: object) -> object:
            self._owner.reached.set()
            await self._owner.release.wait()
            return await attribute(*args, **kwargs)

        return paused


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
    def active_graphs(self) -> ActiveGraphRepository:
        method = "set" if self._owner.pause_on == "set" else ""
        return cast(ActiveGraphRepository, _Pausing(self._inner.active_graphs, self._owner, method))

    @property
    def graph_drafts(self) -> GraphDraftRepository:
        method = "delete" if self._owner.pause_on == "delete" else ""
        return cast(GraphDraftRepository, _Pausing(self._inner.graph_drafts, self._owner, method))


class _PausingFactory:
    def __init__(self, inner: UnitOfWorkFactory, *, pause_on: str) -> None:
        self._inner = inner
        self.pause_on = pause_on
        self.reached = asyncio.Event()
        self.release = asyncio.Event()

    def __call__(self) -> UnitOfWork:
        return cast(UnitOfWork, _PausingUnitOfWork(self._inner(), self))
