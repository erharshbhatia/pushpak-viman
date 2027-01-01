"""Bootstrap wiring of stored graphs: every process loads from the database, reloads in
the background, and routes on the active version without a restart."""

import asyncio
from pathlib import Path

from engine.bootstrap import (
    Container,
    build_container,
    build_conversation_engine,
    keep_graphs_loaded,
)
from engine.domain.contact import ContactChannel
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.persistence.memory.graph_notifier import MemoryGraphChangeNotifier
from engine.persistence.postgres.graph_notifier import PostgresGraphChangeNotifier
from tests.builder.conftest import ACTOR, bump_version, import_dir, lifecycle, until
from tests.conftest import make_settings

SURVEY_2 = GraphRef("toy_survey", 2)


async def test_containers_carry_a_graph_change_notifier_per_backend() -> None:
    postgres = build_container(make_settings(), configure_logs=False)
    memory = build_container(make_settings(), persistence="memory", configure_logs=False)
    try:
        assert isinstance(postgres.graph_notifier, PostgresGraphChangeNotifier)
        assert isinstance(memory.graph_notifier, MemoryGraphChangeNotifier)
    finally:
        await postgres.aclose()
        await memory.aclose()


async def test_processes_load_on_start_reload_on_change_and_stop_the_reloader(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    registry = GraphRegistry()
    engine = build_conversation_engine(container, registry)
    try:
        async with keep_graphs_loaded(container, registry, extension_hooks=[]):
            assert GraphRef("toy_survey", 1) in registry
            first = engine.router.select("toy_survey", channel=ContactChannel.CLI)
            assert first is not None
            assert first.graph == "toy_survey@1"

            bump_version(toy_dir, "toy_survey", 2, extra="New")
            await import_dir(container, toy_dir, env)
            await lifecycle(container).activate(SURVEY_2, actor=ACTOR)
            await until(lambda: registry.active("toy_survey") == SURVEY_2)

            moved = engine.router.select("toy_survey", channel=ContactChannel.CLI)
            assert moved is not None
            assert moved.graph == "toy_survey@2"
        await asyncio.sleep(0)
        assert not [t for t in asyncio.all_tasks() if t.get_name() == "graph-reloader"]
    finally:
        await engine.aclose()


async def test_an_empty_database_starts_the_process_with_no_graphs(container: Container) -> None:
    registry = GraphRegistry()

    async with keep_graphs_loaded(container, registry, extension_hooks=[]):
        assert len(registry) == 0
        assert registry.active_roots() == []
