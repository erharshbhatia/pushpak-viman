"""Who may be active, checked where the active set changes.

- `activate` and `import --activate` refuse a version whose intent another active root
  serves, reading the database under the tenant's activation lock;
- routing on a clash that got past that rule loses only the graphs involved;
- a version pinned in settings as a special graph cannot be retired, and the processes that
  take turns refuse to start without their special graphs;
- a failed change notification after a commit is logged, never reported as a failure;
- an activation that meets a concurrent retire is skipped with a note.
"""

import copy
from dataclasses import replace
from pathlib import Path
from types import TracebackType
from typing import Self, cast

import pytest

from engine.application.builder.lifecycle import Activated, Retired
from engine.application.builder.results import RefusalCode, Refused
from engine.bootstrap import (
    Container,
    SpecialGraphsMissing,
    build_container,
    build_graph_admin,
    keep_graphs_loaded,
)
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.domain.values import JsonValue
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.graph_active import ActiveGraphRepository
from engine.persistence.ports.graph_notifier import GraphChangeNotifier
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.routing.catalog import ActiveCatalog
from engine.settings import Settings
from tests.builder.conftest import (
    ACTOR,
    import_dir,
    lifecycle,
    loader_for,
    point,
    renamed,
    store_document,
    toy_document,
)
from tests.conftest import make_settings

OTHER_1 = GraphRef("other", 1)


def _other_serving(intent: str, *, graph_id: str = "other") -> dict[str, JsonValue]:
    """A root graph like `toy_survey` under another id, declaring `intent`."""
    document = copy.deepcopy(toy_document("toy_survey@1"))
    renamed(document, graph_id)
    document["intents"] = [{"id": intent, "description": f"{graph_id} {intent}"}]
    return document


async def _seeded(container: Container, toy_dir: Path, env: ValidationEnv) -> None:
    result = await import_dir(container, toy_dir, env)  # toy_survey@1 active (intent toy_survey)
    assert result.ok


async def test_activating_a_version_whose_intent_another_active_root_serves_is_refused(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await _seeded(container, toy_dir, env)
    await store_document(container, _other_serving("toy_survey"))

    result = await lifecycle(container).activate(OTHER_1, actor=ACTOR)

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.INTENT_CLASH
    assert "toy_survey@1" in result.reason
    async with container.uow_factory() as uow:
        assert await uow.active_graphs.get("default", "other") is None


async def test_import_activate_refuses_a_clashing_root_and_fails_the_import(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await _seeded(container, toy_dir, env)
    clash = toy_dir / "zz_other"
    clash.mkdir()
    text = (toy_dir / "toy_survey" / "graph.yaml").read_text()
    (clash / "graph.yaml").write_text(
        text.replace("id: toy_survey\n  version", "id: other\n  version", 1)
    )

    result = await import_dir(container, toy_dir, env)

    other = next(o for o in result.outcomes if o.ref == "other@1")
    assert other.activation_refused
    assert not other.activated
    assert "already served by the active version toy_survey@1" in other.detail
    assert not result.ok


async def test_routing_on_a_clash_keeps_every_graph_not_involved(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """Pointers written around the rule cost only the clashing graph, in a fresh process
    too; the previously offered graph keeps its intent."""
    await _seeded(container, toy_dir, env)
    await store_document(container, _other_serving("elsewhere", graph_id="third"))
    await point(container, "third", 1)
    loader = loader_for(container)
    await loader.load()
    catalog = ActiveCatalog(loader.registry)
    assert catalog.current().get("toy_survey") is not None

    await store_document(container, _other_serving("toy_survey", graph_id="a_clash"))
    await point(container, "a_clash", 1)
    await loader.load()
    fresh = ActiveCatalog(loader.registry)

    for current in (catalog.current(), fresh.current()):
        survey = current.get("toy_survey")
        assert survey is not None
        assert current.get("elsewhere") is not None  # not involved: always offered
    kept = catalog.current().get("toy_survey")
    assert kept is not None
    assert kept.graph == "toy_survey@1"  # the previously offered graph keeps its intent
    assert len([e for e in fresh.current().entries() if e.intent == "toy_survey"]) == 1


async def test_a_special_graph_pinned_in_settings_cannot_be_retired(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await _seeded(container, toy_dir, env)
    pinned = container.settings.model_copy(
        update={
            "conversation": container.settings.conversation.model_copy(
                update={"handoff_graph": "toy_rating@1"}
            )
        }
    )
    admin = build_graph_admin(_with_settings(container, pinned))

    result = await admin.lifecycle.retire(GraphRef("toy_rating", 1), actor=ACTOR)

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.PINNED_IN_SETTINGS


async def test_turn_taking_processes_refuse_to_start_without_their_special_graphs(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator, toy_dir: Path, env: ValidationEnv
) -> None:
    """The first safety-preempted turn must never meet a missing graph."""
    settings = make_settings()
    specials = settings.conversation.model_copy(
        update={"emergency_graph": "toy_survey@1", "handoff_graph": "toy_rating@1"}
    )
    container = build_container(
        settings.model_copy(update={"conversation": specials}),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    try:
        with pytest.raises(SpecialGraphsMissing, match="make seed-graphs"):
            async with keep_graphs_loaded(
                container, GraphRegistry(), extension_hooks=[], require_special=True
            ):
                pass
        async with keep_graphs_loaded(container, GraphRegistry(), extension_hooks=[]):
            pass  # the worker may start without them
        await import_dir(container, toy_dir, env)
        registry = GraphRegistry()
        async with keep_graphs_loaded(
            container, registry, extension_hooks=[], require_special=True
        ):
            assert GraphRef("toy_rating", 1) in registry
    finally:
        await container.aclose()


async def test_a_failed_notification_after_the_commit_is_not_a_failure(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """L3: the notification is a hint; the poll delivers the change anyway."""
    failing = _with_notifier(container, _FailingNotifier())
    imported = await import_dir(failing, toy_dir, env)
    await store_document(container, _other_serving("other_intent"))
    admin = build_graph_admin(failing)

    activated = await admin.lifecycle.activate(OTHER_1, actor=ACTOR)

    assert imported.ok
    assert isinstance(activated, Activated)
    assert activated.changed


async def test_an_import_activation_that_meets_a_concurrent_retire_is_skipped(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """L4: `set` raising `ConcurrencyConflict` (retired meanwhile) is a note, not a crash."""
    racing = _with_uow_factory(container, _RetiringFactory(container.uow_factory))

    result = await import_dir(racing, toy_dir, env)

    survey = next(o for o in result.outcomes if o.ref == "toy_survey@1")
    assert not survey.activated
    assert "retired meanwhile" in survey.detail
    assert result.ok


async def test_retire_still_works_for_versions_not_pinned(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await _seeded(container, toy_dir, env)
    await store_document(container, _other_serving("other_intent"))

    assert isinstance(await lifecycle(container).retire(OTHER_1, actor=ACTOR), Retired)


def _with_settings(container: Container, settings: Settings) -> Container:
    return replace(container, settings=settings)


def _with_notifier(container: Container, notifier: GraphChangeNotifier) -> Container:
    return replace(container, graph_notifier=notifier)


def _with_uow_factory(container: Container, factory: UnitOfWorkFactory) -> Container:
    return replace(container, uow_factory=factory)


class _FailingNotifier:
    async def listen(self) -> None:
        return None

    async def notify(self) -> None:
        raise ConnectionError("database unavailable for NOTIFY")

    async def wait(self, *, timeout_s: float) -> bool:
        return False

    async def close(self) -> None:
        return None


class _RetiringActive:
    def __init__(self, inner: ActiveGraphRepository) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> object:
        return getattr(self._inner, name)

    async def set(self, *args: object, **kwargs: object) -> object:
        raise ConcurrencyConflict("graph toy_survey@1 is retired")


class _RetiringUnitOfWork:
    def __init__(self, inner: UnitOfWork) -> None:
        self._inner = inner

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
        return cast(ActiveGraphRepository, _RetiringActive(self._inner.active_graphs))


class _RetiringFactory:
    def __init__(self, inner: UnitOfWorkFactory) -> None:
        self._inner = inner

    def __call__(self) -> UnitOfWork:
        return cast(UnitOfWork, _RetiringUnitOfWork(self._inner()))
