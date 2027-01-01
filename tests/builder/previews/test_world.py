"""World collection shared by checks and previews (`application/builder/world.py`):
active roots, pinned graphs and their subgraphs transitively; provided refs never read;
missing refs reported; and the preview clash rule (the target wins its intents)."""

from pathlib import Path

from engine.application.builder.world import (
    collect_world,
    leave_out_clashes,
    live_active,
    subgraph_refs,
)
from engine.bootstrap import Container
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from tests.builder.conftest import import_dir, point, renamed, store_document, toy_document

TENANT = "default"
SURVEY = GraphRef("toy_survey", 1)
RATING = GraphRef("toy_rating", 1)


async def test_a_world_holds_the_active_roots_and_their_subgraphs(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    assert (await import_dir(container, toy_dir, env)).ok

    async with container.uow_factory() as uow:
        active = await live_active(uow, TENANT)
        world = await collect_world(uow, TENANT, active=active)

    assert active == {"toy_survey": 1}
    assert [(row.graph_id, row.version) for row in world.rows] == [
        ("toy_rating", 1),
        ("toy_survey", 1),
    ]
    assert world.missing == ()


async def test_provided_refs_are_not_read_and_missing_refs_are_reported(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    assert (await import_dir(container, toy_dir, env)).ok

    async with container.uow_factory() as uow:
        world = await collect_world(
            uow,
            TENANT,
            active={},
            pinned=[GraphRef("emergency", 1)],
            seeds=[RATING, SURVEY],
            provided={SURVEY},
        )

    assert [(row.graph_id, row.version) for row in world.rows] == [("toy_rating", 1)]
    assert world.missing == (GraphRef("emergency", 1),)


async def test_an_active_root_declaring_a_target_intent_is_left_out_with_a_note(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    assert (await import_dir(container, toy_dir, env)).ok
    twin = toy_document("toy_survey@1")
    renamed(twin, "toy_survey_twin")
    await store_document(container, twin)
    await point(container, "toy_survey_twin", 1)

    async with container.uow_factory() as uow:
        active = await live_active(uow, TENANT)
        kept = await leave_out_clashes(
            uow, TENANT, active=active, target="toy_survey", intents={"toy_survey"}
        )
        unclashed = await leave_out_clashes(
            uow, TENANT, active=active, target="toy_survey", intents={"other"}
        )

    assert kept.active == {"toy_survey": 1}
    assert kept.notes == (
        "toy_survey_twin@1 left out of this world: it declares toy_survey, which the target serves",
    )
    assert unclashed.active == active
    assert unclashed.notes == ()


def test_subgraph_refs_of_a_document_that_does_not_parse_are_empty() -> None:
    assert subgraph_refs(toy_document("toy_survey@1")) == {RATING}
    assert subgraph_refs({"graph": "nonsense"}) == frozenset()
