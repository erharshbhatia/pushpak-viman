"""`rengine graph import|export|list|activate|offline|retire` over memory repositories."""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from engine.bootstrap import build_container, build_graph_admin, build_graph_validation_env
from engine.domain.clock import FrozenClock
from engine.entrypoints.cli import CliDependencies, create_app
from engine.entrypoints.graph_commands import GraphAdmin
from engine.graph.linter.context import ValidationEnv
from engine.graph.tools import TargetEnvironment
from engine.persistence.memory.store import MemoryStore
from tests.builder.conftest import bump_version
from tests.conftest import FROZEN_AT, make_settings

type Invoke = Callable[..., Result]


@pytest.fixture
def invoke() -> Invoke:
    """Each command opens its own container on one shared memory store (one database)."""
    store = MemoryStore()

    @asynccontextmanager
    async def admin() -> AsyncIterator[GraphAdmin]:
        container = build_container(
            make_settings(),
            clock=FrozenClock(FROZEN_AT),
            persistence="memory",
            memory_store=store,
            configure_logs=False,
        )
        try:
            yield build_graph_admin(container)
        finally:
            await container.aclose()

    factory: Callable[[], AbstractAsyncContextManager[GraphAdmin]] = admin
    app = create_app(
        CliDependencies(
            graph_env=lambda target, _: build_graph_validation_env(target=target), graphs=factory
        )
    )
    runner = CliRunner()

    def run(*args: str) -> Result:
        return runner.invoke(app, ["graph", *args])

    return run


def test_import_reports_each_graph_and_a_second_run_changes_nothing(
    invoke: Invoke, toy_dir: Path
) -> None:
    first = invoke("import", str(toy_dir), "--activate", "--actor", "me")
    second = invoke("import", str(toy_dir), "--activate")

    assert first.exit_code == 0, first.output
    assert "toy_rating@1: IMPORTED\n" in first.output
    assert "toy_survey@1: IMPORTED (activated)" in first.output
    assert "2 graphs: 2 imported, 0 unchanged, 0 failed; 1 activated" in first.output
    assert second.exit_code == 0, second.output
    assert "2 graphs: 0 imported, 2 unchanged, 0 failed; 0 activated" in second.output


def test_import_exits_1_on_a_conflict(invoke: Invoke, toy_dir: Path) -> None:
    invoke("import", str(toy_dir))
    graph_file = toy_dir / "toy_survey" / "graph.yaml"
    graph_file.write_text(graph_file.read_text().replace("  title: ", "  title: Edited ", 1))

    result = invoke("import", str(toy_dir))

    assert result.exit_code == 1
    assert "toy_survey@1: CONFLICT" in result.output


def test_list_shows_kind_active_version_and_every_version(invoke: Invoke, toy_dir: Path) -> None:
    bump_version(toy_dir, "toy_survey", 2, extra="New")
    invoke("import", str(toy_dir), "--activate")

    result = invoke("list")

    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0].split() == ["GRAPH", "KIND", "ACTIVE", "VERSIONS"]
    assert lines[1].split() == ["toy_rating", "SUBGRAPH", "-", "1", "PUBLISHED"]
    assert lines[2].split() == ["toy_survey", "ROOT", "1", "1", "PUBLISHED,", "2", "PUBLISHED"]
    assert lines[3] == "2 graphs, 1 with an active version"


def test_list_on_an_empty_database_says_how_to_seed(invoke: Invoke) -> None:
    result = invoke("list")

    assert result.exit_code == 0
    assert "rengine graph import graphs/ --activate" in result.output


def test_activate_moves_the_pointer_and_refuses_subgraphs_and_retired_versions(
    invoke: Invoke, toy_dir: Path
) -> None:
    bump_version(toy_dir, "toy_survey", 2, extra="New")
    invoke("import", str(toy_dir), "--activate")

    moved = invoke("activate", "toy_survey@2")
    again = invoke("activate", "toy_survey@2")
    subgraph = invoke("activate", "toy_rating@1")
    retired = invoke("retire", "toy_survey@1")
    back = invoke("activate", "toy_survey@1")
    unknown = invoke("activate", "toy_survey@9")

    assert moved.exit_code == 0
    assert "toy_survey@2 is now active (was version 1)" in moved.output
    assert "already active" in again.output
    assert subgraph.exit_code == 1
    assert "subgraph" in subgraph.output
    assert retired.exit_code == 0, retired.output
    assert "toy_survey@1 retired (0 open traversals still pinned)" in retired.output
    assert back.exit_code == 1
    assert "retired" in back.output
    assert unknown.exit_code == 1
    assert "not stored" in unknown.output


def test_retire_refuses_the_active_version(invoke: Invoke, toy_dir: Path) -> None:
    invoke("import", str(toy_dir), "--activate")

    result = invoke("retire", "toy_survey@1")

    assert result.exit_code == 1
    assert "is the active version" in result.output


def test_offline_removes_the_pointer_and_retire_then_works(invoke: Invoke, toy_dir: Path) -> None:
    invoke("import", str(toy_dir), "--activate")

    offline = invoke("offline", "toy_survey")
    again = invoke("offline", "toy_survey")
    subgraph = invoke("offline", "toy_rating")
    unknown = invoke("offline", "nothing_here")
    listed = invoke("list")
    retired = invoke("retire", "toy_survey@1")

    assert offline.exit_code == 0, offline.output
    assert "toy_survey is offline (was version 1; 0 open traversals finish on it)" in (
        offline.output
    )
    assert "already offline" in again.output
    assert subgraph.exit_code == 1
    assert "subgraph" in subgraph.output
    assert unknown.exit_code == 1
    assert "no stored version" in unknown.output
    assert "0 with an active version" in listed.output
    assert retired.exit_code == 0, retired.output


def test_a_malformed_reference_is_a_usage_error(invoke: Invoke) -> None:
    result = invoke("activate", "toy_survey")

    assert result.exit_code == 2
    assert "is not id@version" in result.output


def test_export_writes_the_files_and_refuses_to_overwrite_without_force(
    invoke: Invoke, toy_dir: Path, tmp_path: Path
) -> None:
    invoke("import", str(toy_dir))
    target = tmp_path / "out" / "toy_survey"

    written = invoke("export", "toy_survey@1", str(target))
    refused = invoke("export", "toy_survey@1", str(target))
    forced = invoke("export", "toy_survey@1", str(target), "--force")

    assert written.exit_code == 0, written.output
    assert (target / "graph.yaml").is_file()
    assert not (target / "tests.yaml").exists()  # stored without scenarios
    assert refused.exit_code == 1
    assert "pass --force" in refused.output
    assert forced.exit_code == 0


def test_stored_graph_commands_report_when_not_wired(toy_dir: Path) -> None:
    app = create_app(CliDependencies(graph_env=lambda t, _: build_graph_validation_env(target=t)))

    result = CliRunner().invoke(app, ["graph", "list"])

    assert result.exit_code == 1
    assert "not wired" in result.output


def test_import_validates_for_the_configured_target_unless_env_says_otherwise(
    toy_dir: Path,
) -> None:
    """L7: processes load stored graphs for `RE_TOOLS__TARGET`; import validates the same way
    by default (`--env` still overrides)."""
    targets: list[TargetEnvironment] = []

    def graph_env(target: TargetEnvironment, _: Sequence[str]) -> ValidationEnv:
        targets.append(target)
        return build_graph_validation_env(target=target)

    app = create_app(
        CliDependencies(graph_env=graph_env, graph_target=lambda: TargetEnvironment.UAT)
    )
    runner = CliRunner()

    runner.invoke(app, ["graph", "import", str(toy_dir)])
    runner.invoke(app, ["graph", "import", str(toy_dir), "--env", "local"])

    assert targets == [TargetEnvironment.UAT, TargetEnvironment.LOCAL]
