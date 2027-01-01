"""Preview-world adapter tests: rows built the way `rengine graph import` stores them,
specs for `SimulatorPreviewWorlds.open`, and button presses by option id from a feed."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from connectors_gpucloud.extension import install as install_gpucloud
from engine.application.builder.importing import plan_import
from engine.application.builder.ports import WorldRefused, WorldSpec
from engine.application.conversation_feed import Feed
from engine.bootstrap import build_graph_validation_env
from engine.conversation.payloads import ConversationPayload
from engine.domain.graph_record import GraphKindName, PublishedGraph
from engine.response.composer_types import ButtonPayload
from engine.runtime.graphs import published_graph
from engine.settings import ModelSettings
from simulator.preview import SimulatorPreviewWorlds
from simulator.preview_world import SimulatorPreviewWorld
from tests.conftest import REPO_ROOT

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
"""The mock fixtures' "today"."""
CHECK_GRAPHS = Path(__file__).parents[1] / "checks" / "graphs"
TOY_GRAPHS = Path(__file__).parents[2] / "runtime" / "fixtures" / "toy"
HARNESS_GRAPHS = Path(__file__).parents[1] / "harness" / "graphs"
REPO_GRAPHS = REPO_ROOT / "graphs"


def stored_rows(directory: Path) -> tuple[tuple[PublishedGraph, ...], dict[str, int]]:
    """Every graph under `directory` as a published row, and each root as active."""
    plan = plan_import(directory, build_graph_validation_env(extension_hooks=[install_gpucloud]))
    assert not plan.rejected, plan.rejected
    rows = tuple(
        published_graph(c.graph, tenant_id="default", now=AT, published_by="t")
        for c in plan.candidates
    )
    active = {row.graph_id: row.version for row in rows if row.kind is GraphKindName.ROOT}
    return rows, active


def world_spec(
    directory: Path,
    installed_as: str,
    *,
    start_intent: str | None = None,
    fixture: str | None = "healthy",
    channel: str = "web",
    user_key: str | None = None,
    rows: tuple[PublishedGraph, ...] | None = None,
) -> WorldSpec:
    stored, active = stored_rows(directory)
    return WorldSpec(
        preview_id="0192f000-0000-7000-8000-000000000001",
        rows=stored if rows is None else rows,
        active=active,
        installed_as=installed_as,
        channel=channel,
        start_at=AT,
        fixture=fixture,
        user_key=user_key,
        start_intent=start_intent,
    )


def option_payload(feed: Feed, option: str) -> str:
    """The payload of the latest reply's choice whose option id (or intent) is `option`."""
    for entry in reversed(feed.entries):
        if entry.message is None:
            continue
        for choice in entry.message.choices:
            graph = ButtonPayload.decode(choice.payload)
            conversation = ConversationPayload.decode(choice.payload)
            if (graph is not None and graph.option_id == option) or (
                conversation is not None and conversation.argument == option
            ):
                return choice.payload
        break
    raise AssertionError(f"no choice {option!r} in the latest reply: {texts(feed)}")


def texts(feed: Feed) -> list[str]:
    return [e.message.text or "" for e in feed.entries if e.message is not None]


@pytest.fixture
def adapter() -> SimulatorPreviewWorlds:
    """No model key: every world here is driven by buttons (Layer 1)."""
    return SimulatorPreviewWorlds(models=ModelSettings(google_api_key=None))


@pytest.fixture
async def opened(adapter: SimulatorPreviewWorlds) -> AsyncIterator[list[SimulatorPreviewWorld]]:
    """Worlds a test opened (via `open_world`), closed at the end."""
    worlds: list[SimulatorPreviewWorld] = []
    yield worlds
    for world in worlds:
        await world.aclose()


async def open_world(
    adapter: SimulatorPreviewWorlds, spec: WorldSpec, opened: list[SimulatorPreviewWorld]
) -> SimulatorPreviewWorld:
    world = await adapter.open(spec)
    assert not isinstance(world, WorldRefused), world
    opened.append(world)
    return world
