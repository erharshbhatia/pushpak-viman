"""`GraphExporter`: stored version → files → import again, same checksum."""

from pathlib import Path

import pytest

from engine.application.builder.exporting import ExportedGraph, GraphExporter
from engine.application.builder.importing import ImportStatus, plan_import
from engine.application.builder.results import Missing
from engine.bootstrap import Container, build_container, build_graph_validation_env
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.graph.compiled import GraphRef
from engine.graph.loader import load_graph_file
from engine.graph.validation import validate_path
from tests.builder.conftest import import_dir
from tests.conftest import DEMO_GRAPHS, make_settings
from tests.reserve.extension import install


async def _checksums(container: Container) -> dict[str, str]:
    async with container.uow_factory() as uow:
        page = await uow.graphs.list_resolvable("default", limit=100)
    return {f"{row.graph_id}@{row.version}": row.checksum for row in page.items}


async def test_every_demo_graph_round_trips_through_export_with_the_same_checksum(
    container: Container, tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: UuidV7Generator
) -> None:
    env = build_graph_validation_env(extension_hooks=[install])
    imported = await import_dir(container, DEMO_GRAPHS, env)
    assert imported.ok, imported.outcomes
    originals = await _checksums(container)
    assert len(originals) == 10
    exporter = GraphExporter(uow_factory=container.uow_factory, tenant_id="default")
    out = tmp_path / "exported"
    for ref in originals:
        exported = await exporter.export(GraphRef.parse(ref) or pytest.fail(ref))
        assert isinstance(exported, ExportedGraph), exported
        directory = out / ref.split("@")[0]
        directory.mkdir(parents=True)
        (directory / "graph.yaml").write_text(exported.graph_yaml)
        if exported.tests_yaml is not None:
            (directory / "tests.yaml").write_text(exported.tests_yaml)

    assert all(report.is_valid for report in validate_path(out, env))
    fresh = build_container(
        make_settings(), clock=frozen_clock, ids=seeded_ids, persistence="memory"
    )
    again = await import_dir(fresh, out, env)
    assert again.ok
    assert await _checksums(fresh) == originals
    back_home = await import_dir(container, out, env)
    assert {o.status for o in back_home.outcomes} == {ImportStatus.UNCHANGED}
    assert not any("scenarios differ" in o.detail for o in back_home.outcomes)
    await fresh.aclose()


async def test_the_export_says_comments_are_not_kept_and_carries_the_scenarios(
    container: Container, toy_dir: Path
) -> None:
    (toy_dir / "toy_survey" / "tests.yaml").write_text(
        "# a comment the export cannot keep\nscenarios:\n  - id: T1\n    script: []\n"
    )
    env = build_graph_validation_env()
    await import_dir(container, toy_dir, env)
    exporter = GraphExporter(uow_factory=container.uow_factory, tenant_id="default")

    survey = await exporter.export(GraphRef("toy_survey", 1))
    rating = await exporter.export(GraphRef("toy_rating", 1))

    assert isinstance(survey, ExportedGraph)
    assert survey.graph_yaml.startswith("# toy_survey@1 exported from the database")
    assert "Comments are not preserved" in survey.graph_yaml
    assert survey.tests_yaml is not None
    tests_file = toy_dir / "out.yaml"
    tests_file.write_text(survey.tests_yaml)
    loaded = load_graph_file(tests_file)
    assert not isinstance(loaded, list)
    assert loaded.data == {"scenarios": [{"id": "T1", "script": []}]}
    assert isinstance(rating, ExportedGraph)
    assert rating.tests_yaml is None
    assert plan_import(toy_dir, env).rejected == ()


async def test_exporting_a_version_that_is_not_stored_is_refused(container: Container) -> None:
    exporter = GraphExporter(uow_factory=container.uow_factory, tenant_id="default")

    assert await exporter.export(GraphRef("nope", 1)) == Missing("nope@1 is not stored")
