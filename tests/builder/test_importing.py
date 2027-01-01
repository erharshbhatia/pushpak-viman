"""`plan_import` + `GraphImporter`: files into the database."""

from pathlib import Path

from engine.application.builder.importing import ImportStatus, plan_import
from engine.bootstrap import Container, build_graph_importer
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import GraphStatus
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from tests.builder.conftest import ACTOR, bump_version, import_dir, lifecycle

TESTS_YAML = """scenarios:
  - id: T1
    title: says hello
    script:
      - user: "hi"
"""


async def _events(container: Container, graph_id: str) -> list[GraphEvent]:
    async with container.uow_factory() as uow:
        page = await uow.graph_events.list_for("default", graph_id, limit=50)
    return list(page.items)


def _statuses(outcomes: object) -> dict[str | None, ImportStatus]:
    assert isinstance(outcomes, tuple)
    return {o.ref: o.status for o in outcomes}


async def test_new_graphs_are_stored_subgraphs_first_with_scenarios_and_audit_events(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    (toy_dir / "toy_survey" / "tests.yaml").write_text(TESTS_YAML)

    result = await import_dir(container, toy_dir, env, activate=False)

    assert result.ok
    assert [o.ref for o in result.outcomes] == ["toy_rating@1", "toy_survey@1"]
    assert {o.status for o in result.outcomes} == {ImportStatus.IMPORTED}
    async with container.uow_factory() as uow:
        survey = await uow.graphs.get("default", "toy_survey", 1)
        pointer = await uow.active_graphs.get("default", "toy_survey")
    assert survey is not None
    assert survey.status is GraphStatus.PUBLISHED
    assert survey.published_by == f"import:{ACTOR}"
    assert survey.scenarios == ({"id": "T1", "title": "says hello", "script": [{"user": "hi"}]},)
    assert pointer is None
    events = await _events(container, "toy_survey")
    assert [(e.kind, e.version, e.actor) for e in events] == [
        (GraphEventKind.IMPORTED, 1, f"import:{ACTOR}")
    ]


async def test_activate_points_only_root_graphs_that_have_no_pointer(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env, activate=True)
    bump_version(toy_dir, "toy_survey", 2, extra="New")

    result = await import_dir(container, toy_dir, env, activate=True)

    assert _statuses(result.outcomes) == {
        "toy_rating@1": ImportStatus.UNCHANGED,
        "toy_survey@1": ImportStatus.UNCHANGED,
        "toy_survey@2": ImportStatus.IMPORTED,
    }
    assert not any(o.activated for o in result.outcomes)
    async with container.uow_factory() as uow:
        survey = await uow.active_graphs.get("default", "toy_survey")
        rating = await uow.active_graphs.get("default", "toy_rating")
    assert survey is not None
    assert survey.version == 1  # the pointer set by the first import stays
    assert rating is None  # subgraphs have no active version
    kinds = [e.kind for e in await _events(container, "toy_survey")]
    assert kinds.count(GraphEventKind.ACTIVATED) == 1


async def test_a_second_import_changes_nothing_and_announces_nothing(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env, activate=True)
    assert await container.graph_notifier.wait(timeout_s=0.01)
    before = await _events(container, "toy_survey")

    again = await import_dir(container, toy_dir, env, activate=True)

    assert again.ok
    assert {o.status for o in again.outcomes} == {ImportStatus.UNCHANGED}
    assert await _events(container, "toy_survey") == before
    assert not await container.graph_notifier.wait(timeout_s=0.01)


async def test_different_content_under_a_stored_version_is_a_conflict_and_writes_nothing(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    graph_file = toy_dir / "toy_survey" / "graph.yaml"
    graph_file.write_text(graph_file.read_text().replace("  title: ", "  title: Edited ", 1))
    async with container.uow_factory() as uow:
        stored = await uow.graphs.get("default", "toy_survey", 1)

    result = await import_dir(container, toy_dir, env)

    assert not result.ok
    conflict = next(o for o in result.outcomes if o.ref == "toy_survey@1")
    assert conflict.status is ImportStatus.CONFLICT
    assert "bump graph.version" in conflict.detail
    async with container.uow_factory() as uow:
        assert await uow.graphs.get("default", "toy_survey", 1) == stored


async def test_an_invalid_graph_is_rejected_and_the_others_are_imported(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    broken = bump_version(toy_dir, "toy_survey", 2)
    path = broken / "graph.yaml"
    path.write_text(path.read_text().replace("edges: {next: ask_name}", "edges: {next: nowhere}"))

    result = await import_dir(container, toy_dir, env)

    statuses = _statuses(result.outcomes)
    assert statuses["toy_survey@2"] is ImportStatus.INVALID
    assert statuses["toy_survey@1"] is ImportStatus.IMPORTED
    invalid = next(o for o in result.outcomes if o.ref == "toy_survey@2")
    assert "V002" in invalid.detail
    async with container.uow_factory() as uow:
        assert await uow.graphs.get("default", "toy_survey", 2) is None


async def test_a_caller_whose_subgraph_is_not_stored_is_not_imported(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """A single graph directory validates against its siblings, but only it is imported."""
    result = await import_dir(container, toy_dir / "toy_survey", env)

    assert _statuses(result.outcomes) == {"toy_survey@1": ImportStatus.MISSING_DEPENDENCY}
    assert "toy_rating@1" in result.outcomes[0].detail


async def test_an_unreadable_tests_file_rejects_the_graph(
    toy_dir: Path, env: ValidationEnv
) -> None:
    (toy_dir / "toy_survey" / "tests.yaml").write_text("scenarios: {not: a list}\n")

    plan = plan_import(toy_dir, env)

    assert [o.ref for o in plan.rejected] == ["toy_survey@1"]
    assert plan.rejected[0].status is ImportStatus.INVALID
    assert [c.graph.ref for c in plan.candidates] == [GraphRef("toy_rating", 1)]


async def test_a_retired_version_is_not_activated_by_import(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    bump_version(toy_dir, "toy_survey", 2, extra="New")
    await import_dir(container, toy_dir, env, activate=False)
    await lifecycle(container).retire(GraphRef("toy_survey", 1), actor=ACTOR)
    only_v1 = plan_import(toy_dir / "toy_survey", env)

    result = await build_graph_importer(container).apply(only_v1, actor=ACTOR, activate=True)

    assert result.outcomes[0].status is ImportStatus.UNCHANGED
    assert not result.outcomes[0].activated
    assert "retired" in result.outcomes[0].detail
