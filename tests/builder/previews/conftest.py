"""Preview service tests: memory repositories with the toy graphs stored, the builder
services wired by bootstrap, and `ScriptedWorlds`, a hand-written double of the engine's own
`PreviewWorlds` port. It stands in for the simulator's world, never for a model:
it answers every action with an empty feed and records what it was asked; a test scripts a
traversal failure by appending to `failed` (and `fail_next` adds one on the next action)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from pydantic import SecretStr

from engine.application.builder.importing import plan_import
from engine.application.builder.ports import (
    FailedVisit,
    PreviewOptions,
    WorldRefused,
    WorldSpec,
)
from engine.application.builder.previews import PreviewService
from engine.application.builder.results import RefusalCode
from engine.application.conversation_feed import Feed, FeedEntry
from engine.application.traversal_report import TraversalReport
from engine.application.web_chat import TurnSent
from engine.bootstrap import (
    Container,
    build_builder_services,
    build_container,
    build_graph_importer,
    build_graph_loader,
    build_graph_validation_env,
)
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.domain.traversal import TraversalId
from engine.entrypoints.api.builder import BuilderServices
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.settings import BuilderSettings, ModelSettings, Settings, ToolSettings, WebSettings
from tests.builder.conftest import import_dir
from tests.conftest import DEMO_GRAPHS, make_settings
from tests.reserve.extension import HOOK, install

ACTOR = "tester"
CONVERSATION = UUID(int=7)


@dataclass
class ScriptedWorld:
    spec: WorldSpec
    refuse_start: str | None = None
    actions: list[str] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)
    closed: bool = False
    now: datetime | None = None
    failed: list[FailedVisit] = field(default_factory=list)
    fail_next: FailedVisit | None = None
    """Appended to `failed` by the next action (a traversal failing during it)."""
    said: list[FeedEntry] = field(default_factory=list)
    """What every feed of this world answers with (a test appends entries)."""
    conversation: UUID = CONVERSATION
    fail_reads: bool = False
    """`messages` raises (a world that broke before it was closed)."""

    @property
    def clock_at(self) -> datetime:
        return self.now or self.spec.start_at

    @property
    def user_key(self) -> str:
        return self.spec.user_key or "5550100001"

    @property
    def model_calls(self) -> int:
        return len(self.actions)

    async def start(self) -> Feed | WorldRefused:
        self.actions.append("start")
        if self.refuse_start is not None:
            return WorldRefused(self.refuse_start)
        return self._feed()

    async def open_conversation(self, *, new: bool) -> Feed:
        self.actions.append(f"open:{new}")
        return self._feed()

    async def send(
        self, *, message_id: str, text: str | None, button: str | None, after: UUID | None
    ) -> TurnSent:
        duplicate = message_id in self.seen
        self.seen.add(message_id)
        self.actions.append(f"send:{message_id}")
        return TurnSent(feed=self._feed(), duplicate=duplicate, queued=False)

    async def messages(self, *, after: UUID | None) -> Feed:
        self.actions.append("messages")
        if self.fail_reads:
            raise RuntimeError("the world cannot be read")
        return self._feed()

    async def post_event(
        self, *, source: str, key: str | None, status: str, after: UUID | None
    ) -> Feed | WorldRefused:
        self.actions.append(f"event:{source}:{status}:{key}")
        if source != "payment":
            return WorldRefused(f"unknown event source {source!r}", RefusalCode.REFUSED)
        return self._feed()

    async def advance(self, by: timedelta, *, after: UUID | None) -> Feed:
        self.now = self.clock_at + by
        self.actions.append("advance")
        return self._feed()

    async def traversal_report(self, traversal_id: TraversalId) -> TraversalReport | None:
        return None

    async def failures(self) -> tuple[FailedVisit, ...]:
        if self.fail_next is not None:
            self.failed.append(self.fail_next)
            self.fail_next = None
        return tuple(self.failed)

    async def aclose(self) -> None:
        self.closed = True

    def _feed(self) -> Feed:
        cursor = self.said[-1].turn_id if self.said else None
        return Feed(conversation_id=self.conversation, entries=tuple(self.said), cursor=cursor)


@dataclass
class ScriptedWorlds:
    """Builds `ScriptedWorld`s; `refuse_open` / `refuse_start` script a refusal."""

    worlds: list[ScriptedWorld] = field(default_factory=list)
    refuse_open: str | None = None
    refuse_start: str | None = None
    offered: PreviewOptions = field(default_factory=lambda: PreviewOptions(channels=("web", "cli")))

    async def options(self) -> PreviewOptions:
        return self.offered

    async def open(self, spec: WorldSpec) -> ScriptedWorld | WorldRefused:
        if self.refuse_open is not None:
            return WorldRefused(self.refuse_open)
        world = ScriptedWorld(spec=spec, refuse_start=self.refuse_start)
        self.worlds.append(world)
        return world


def preview_settings(
    *, key: str | None = "test-key-never-sent", builder: BuilderSettings | None = None
) -> Settings:
    """Test settings with a model key (the scripted world never calls a model)."""
    return make_settings().model_copy(
        update={
            "models": ModelSettings(google_api_key=SecretStr(key) if key else None),
            "builder": builder or BuilderSettings(),
        }
    )


@dataclass
class PreviewHarness:
    container: Container
    registry: GraphRegistry
    services: BuilderServices
    worlds: ScriptedWorlds

    @property
    def previews(self) -> PreviewService:
        return self.services.previews


async def preview_harness(
    container: Container,
    toy_dir: Path,
    env: ValidationEnv,
    worlds: ScriptedWorlds | None,
    *,
    configured: bool = True,
    connected: ScriptedWorlds | None = None,
) -> PreviewHarness:
    assert (await import_dir(container, toy_dir, env, activate=True)).ok
    registry = GraphRegistry()
    loader = build_graph_loader(container, registry, extension_hooks=[install])
    await loader.load()
    scripted = worlds if worlds is not None else ScriptedWorlds()
    services = build_builder_services(
        container,
        registry,
        loader,
        checker=None,
        extension_hooks=[install],
        preview_worlds=scripted if configured else None,
        connected_test_worlds=connected,
    )
    return PreviewHarness(
        container=container, registry=registry, services=services, worlds=scripted
    )


@pytest.fixture
async def keyed_container(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> AsyncIterator[Container]:
    built = build_container(
        preview_settings(),
        clock=frozen_clock,
        ids=seeded_ids,
        persistence="memory",
        configure_logs=False,
    )
    try:
        yield built
    finally:
        await built.aclose()


@pytest.fixture
async def harness(
    keyed_container: Container, toy_dir: Path, env: ValidationEnv
) -> AsyncIterator[PreviewHarness]:
    built = await preview_harness(keyed_container, toy_dir, env, ScriptedWorlds())
    try:
        yield built
    finally:
        await built.previews.aclose()


async def live_store(clock: FrozenClock, ids: UuidV7Generator, models: ModelSettings) -> Container:
    """The live engine-api store for end-to-end tests: `graphs/` imported and activated, the
    builder on (close it with `aclose`)."""
    settings = preview_settings(builder=BuilderSettings(enabled=True)).model_copy(
        update={
            "models": models,
            "tools": ToolSettings(extension_hooks=[HOOK]),
            "web": WebSettings(static_dir=None),
        }
    )
    container = build_container(
        settings, clock=clock, ids=ids, persistence="memory", configure_logs=False
    )
    plan = plan_import(DEMO_GRAPHS, build_graph_validation_env(extension_hooks=[install]))
    assert (await build_graph_importer(container).apply(plan, actor="t", activate=True)).ok
    return container


@pytest.fixture
async def live(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator, reserve_tenant: None
) -> AsyncIterator[Container]:
    """A live store whose model key is never used (every world here is driven by buttons)."""
    container = await live_store(
        frozen_clock, seeded_ids, ModelSettings(google_api_key=SecretStr("test-key-never-sent"))
    )
    try:
        yield container
    finally:
        await container.aclose()
