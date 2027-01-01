"""`DraftService`: one working copy per graph id, revision-guarded, audited."""

from engine.application.builder.drafts import DraftDeleted
from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.domain.graph_event import GraphEvent, GraphEventKind
from engine.domain.graph_record import GraphDraft, GraphKindName
from engine.domain.values import JsonValue
from engine.graph.tools import TargetEnvironment
from tests.builder.services.conftest import ACTOR, SCENARIOS, TENANT, Builder


async def _events(builder: Builder, graph_id: str) -> list[GraphEvent]:
    async with builder.uow_factory() as uow:
        page = await uow.graph_events.list_for(TENANT, graph_id, limit=50)
    return list(reversed(page.items))  # oldest first


async def _create(builder: Builder, graph_id: str, kind: GraphKindName) -> GraphDraft:
    created = await builder.drafts.create(graph_id, kind=kind, actor=ACTOR)
    assert isinstance(created, GraphDraft), created
    return created


async def test_a_new_draft_is_a_skeleton_that_validates_for_each_kind(builder: Builder) -> None:
    for graph_id, kind in (("greeting", GraphKindName.ROOT), ("helper", GraphKindName.SUBGRAPH)):
        draft = await _create(builder, graph_id, kind)

        assert draft.revision == 1
        assert draft.base_version is None
        assert draft.created_by == draft.updated_by == ACTOR
        header = draft.spec["graph"]
        assert isinstance(header, dict)
        assert (header["id"], header["version"], header["kind"]) == (graph_id, 1, kind.value)
        report = await builder.validation.validate_draft(graph_id, target=TargetEnvironment.PROD)
        assert not isinstance(report, Missing)
        assert report.errors == (), [d.render() for d in report.errors]
        assert report.candidate == f"{graph_id}@1"


async def test_a_draft_from_a_version_copies_its_spec_scenarios_and_layout(
    seeded: Builder,
) -> None:
    async with seeded.uow_factory() as uow:
        stored = await uow.graphs.get(TENANT, "toy_survey", 1)
    assert stored is not None

    draft = await seeded.drafts.create(
        "toy_survey", kind=GraphKindName.ROOT, from_version=1, actor=ACTOR
    )

    assert isinstance(draft, GraphDraft)
    assert draft.base_version == 1
    assert draft.spec == stored.spec
    assert draft.scenarios == stored.scenarios
    events = await _events(seeded, "toy_survey")
    created = events[-1]
    assert created.kind is GraphEventKind.DRAFT_CREATED
    assert created.version == 1
    assert created.details == {"kind": "ROOT", "base_version": 1, "revision": 1}
    assert seeded.notifier.calls == 0  # drafts are invisible to running processes


async def test_create_refuses_a_second_draft_an_unknown_version_a_bad_id_and_another_kind(
    seeded: Builder,
) -> None:
    await _create(seeded, "fresh", GraphKindName.ROOT)

    assert isinstance(
        await seeded.drafts.create("fresh", kind=GraphKindName.ROOT, actor=ACTOR), Conflict
    )
    assert isinstance(
        await seeded.drafts.create(
            "toy_survey", kind=GraphKindName.ROOT, from_version=7, actor=ACTOR
        ),
        Missing,
    )
    bad_id = await seeded.drafts.create("Bad-Id", kind=GraphKindName.ROOT, actor=ACTOR)
    assert isinstance(bad_id, Refused)
    other_kind = await seeded.drafts.create(
        "toy_rating", kind=GraphKindName.ROOT, from_version=1, actor=ACTOR
    )
    assert isinstance(other_kind, Refused)
    assert other_kind.code is RefusalCode.KIND_MISMATCH


async def test_a_new_draft_of_a_stored_graph_id_starts_at_the_next_version(
    seeded: Builder,
) -> None:
    draft = await _create(seeded, "toy_survey", GraphKindName.ROOT)

    header = draft.spec["graph"]
    assert isinstance(header, dict)
    assert header["version"] == 2


async def test_save_bumps_the_revision_and_a_stale_revision_is_a_conflict(
    builder: Builder,
) -> None:
    draft = await _create(builder, "greeting", GraphKindName.ROOT)
    spec: dict[str, JsonValue] = {**draft.spec, "params": {"greeting": "hi"}}

    saved = await builder.drafts.save(
        "greeting",
        spec=spec,
        layout={"nodes": {"reply": {"x": 10, "y": 20}}},
        scenarios=SCENARIOS,
        expected_revision=1,
        actor="second",
    )
    stale = await builder.drafts.save(
        "greeting", spec=draft.spec, layout=None, scenarios=(), expected_revision=1, actor=ACTOR
    )

    assert isinstance(saved, GraphDraft)
    assert saved.revision == 2
    assert saved.updated_by == "second"
    assert saved.created_by == ACTOR
    assert saved.spec == spec
    assert saved.scenarios == SCENARIOS
    assert saved.layout == {"nodes": {"reply": {"x": 10, "y": 20}}}
    assert isinstance(stale, Conflict)
    assert "revision 2, not 1" in stale.reason
    stored = await builder.drafts.get("greeting")
    assert stored == saved
    kinds = [(e.kind, e.details.get("revision")) for e in await _events(builder, "greeting")]
    assert kinds == [(GraphEventKind.DRAFT_CREATED, 1), (GraphEventKind.DRAFT_SAVED, 2)]


async def test_an_invalid_document_can_be_saved(builder: Builder) -> None:
    await _create(builder, "greeting", GraphKindName.ROOT)

    saved = await builder.drafts.save(
        "greeting",
        spec={"graph": {"id": "greeting"}, "nodes": "not a map"},
        layout=None,
        scenarios=(),
        expected_revision=1,
        actor=ACTOR,
    )

    assert isinstance(saved, GraphDraft)
    assert saved.revision == 2


async def test_save_and_delete_of_a_missing_draft_are_missing(builder: Builder) -> None:
    assert isinstance(
        await builder.drafts.save(
            "ghost", spec={}, layout=None, scenarios=(), expected_revision=1, actor=ACTOR
        ),
        Missing,
    )
    assert isinstance(await builder.drafts.delete("ghost", actor=ACTOR), Missing)


async def test_delete_checks_the_revision_and_records_an_event(builder: Builder) -> None:
    await _create(builder, "greeting", GraphKindName.ROOT)

    stale = await builder.drafts.delete("greeting", expected_revision=5, actor=ACTOR)
    deleted = await builder.drafts.delete("greeting", expected_revision=1, actor=ACTOR)

    assert isinstance(stale, Conflict)
    assert deleted == DraftDeleted(graph_id="greeting", revision=1)
    assert await builder.drafts.get("greeting") is None
    kinds = [e.kind for e in await _events(builder, "greeting")]
    assert kinds == [GraphEventKind.DRAFT_CREATED, GraphEventKind.DRAFT_DELETED]
    again = await builder.drafts.create("greeting", kind=GraphKindName.ROOT, actor=ACTOR)
    assert isinstance(again, GraphDraft)
    assert again.revision == 1


async def test_drafts_are_listed_by_graph_id(builder: Builder) -> None:
    for graph_id in ("zeta", "alpha", "mid"):
        await _create(builder, graph_id, GraphKindName.ROOT)

    first = await builder.drafts.list_drafts(limit=2)
    rest = await builder.drafts.list_drafts(limit=2, after=first.next_cursor)

    assert [d.graph_id for d in first.items] == ["alpha", "mid"]
    assert [d.graph_id for d in rest.items] == ["zeta"]
    assert rest.next_cursor is None
