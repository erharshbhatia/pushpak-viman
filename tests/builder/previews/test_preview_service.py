"""`PreviewService` on memory repositories with a scripted world double.

Targets: an active, an inactive and a retired version, and the draft (snapshot, revision
check, validation before any world, staleness after a save and a delete). Limits: open
previews, turns. Lifetime: the idle TTL on the injected clock, the sweep, `end`. Isolation:
no create or action changes a single row of the live store.
"""

from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from engine.application.builder.preview_targets import PreviewRequest
from engine.application.builder.previews import PreviewStarted, PreviewTurn, PreviewView
from engine.application.builder.results import Conflict, Missing, RefusalCode, Refused
from engine.bootstrap import Container, build_builder_services, build_container, build_graph_loader
from engine.domain.clock import FrozenClock
from engine.domain.graph_record import GraphKindName, GraphStatus
from engine.domain.ids import UuidV7Generator
from engine.domain.preview import DraftTarget, PreviewId, TargetKind, VersionTarget
from engine.domain.traversal import TraversalId
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.persistence.memory.store import MemoryStore
from engine.settings import BuilderSettings
from tests.builder.conftest import import_dir, renamed, store_document, toy_document
from tests.builder.previews.conftest import (
    ACTOR,
    PreviewHarness,
    ScriptedWorlds,
    preview_harness,
    preview_settings,
)
from tests.reserve.extension import install

TENANT = "default"


def _version(graph_id: str = "toy_survey", version: int = 1, **kw: Any) -> PreviewRequest:
    return PreviewRequest(target=VersionTarget(graph_id=graph_id, version=version), **kw)


def _draft(graph_id: str = "toy_survey", revision: int | None = None, **kw: Any) -> PreviewRequest:
    return PreviewRequest(target=DraftTarget(graph_id=graph_id, revision=revision), **kw)


async def _started(harness: PreviewHarness, request: PreviewRequest) -> PreviewStarted:
    started = await harness.previews.create(request, actor=ACTOR)
    assert isinstance(started, PreviewStarted), started
    return started


async def _make_draft(harness: PreviewHarness, *, title: str | None = None) -> int:
    created = await harness.services.drafts.create(
        "toy_survey", kind=GraphKindName.ROOT, from_version=1, actor=ACTOR
    )
    assert not isinstance(created, Missing | Conflict | Refused), created
    if title is None:
        return created.revision
    return await _save(harness, title=title)


async def _save(harness: PreviewHarness, *, title: str) -> int:
    draft = await harness.services.drafts.get("toy_survey")
    assert draft is not None
    header = draft.spec["graph"]
    assert isinstance(header, dict)
    saved = await harness.services.drafts.save(
        "toy_survey",
        spec={**draft.spec, "graph": {**header, "title": title}},
        layout=None,
        scenarios=draft.scenarios,
        expected_revision=draft.revision,
        actor=ACTOR,
    )
    assert not isinstance(saved, Missing | Conflict), saved
    return saved.revision


def _store(container: Container) -> MemoryStore:
    assert isinstance(container.db, MemoryStore)
    return container.db


# --- targets ----------------------------------------------------------------------------


async def test_an_active_version_runs_as_itself_among_the_live_roots(
    harness: PreviewHarness,
) -> None:
    started = await _started(harness, _version(start_intent="toy_survey"))

    [world] = harness.worlds.worlds
    session = started.view.session
    assert world.spec.installed_as == "toy_survey@1"
    assert dict(world.spec.active) == {"toy_survey": 1}
    assert world.spec.start_intent == "toy_survey"
    assert {(r.graph_id, r.version) for r in world.spec.rows} == {
        ("toy_survey", 1),
        ("toy_rating", 1),
    }
    assert session.target.kind is TargetKind.VERSION
    assert session.target.checksum is not None
    assert session.target.target_ref == "toy_survey@1"
    assert session.active == ("toy_survey@1",)
    assert started.view.stale is False
    assert world.actions == ["start"]


async def test_an_inactive_version_is_active_in_its_world_only(
    harness: PreviewHarness,
) -> None:
    second = toy_document("toy_survey@1")
    renamed(second, "toy_survey", version=2)
    await store_document(harness.container, second)

    await _started(harness, _version(version=2))

    assert dict(harness.worlds.worlds[0].spec.active) == {"toy_survey": 2}
    async with harness.container.uow_factory() as uow:
        live = await uow.active_graphs.get(TENANT, "toy_survey")
    assert live is not None
    assert live.version == 1


async def test_a_retired_version_runs_as_a_published_copy_with_a_notice(
    harness: PreviewHarness,
) -> None:
    third = toy_document("toy_survey@1")
    renamed(third, "toy_survey", version=3)
    await store_document(harness.container, third, status=GraphStatus.RETIRED)

    started = await _started(harness, _version(version=3))

    row = next(r for r in harness.worlds.worlds[0].spec.rows if r.version == 3)
    assert row.status is GraphStatus.PUBLISHED
    assert started.view.session.target.retired
    assert any("RETIRED" in note for note in started.view.session.notes)
    async with harness.container.uow_factory() as uow:
        stored = await uow.graphs.get(TENANT, "toy_survey", 3)
    assert stored is not None
    assert stored.status is GraphStatus.RETIRED


async def test_an_unknown_version_or_missing_draft_is_missing(harness: PreviewHarness) -> None:
    assert isinstance(await harness.previews.create(_version(version=9), actor=ACTOR), Missing)
    assert isinstance(await harness.previews.create(_draft(), actor=ACTOR), Missing)
    assert harness.worlds.worlds == []


async def test_a_draft_is_snapshotted_and_installed_as_the_next_version(
    harness: PreviewHarness,
) -> None:
    revision = await _make_draft(harness, title="Changed")

    started = await _started(harness, _draft(revision=revision))

    target = started.view.session.target
    assert (target.kind, target.revision, target.installed_version) == (
        TargetKind.DRAFT,
        revision,
        2,
    )
    assert target.candidate_checksum is not None
    assert target.target_ref == f"toy_survey@draft:{revision}"
    row = next(r for r in harness.worlds.worlds[0].spec.rows if r.graph_id == "toy_survey")
    assert row.version == 2
    header = row.spec["graph"]
    assert isinstance(header, dict)
    assert header["title"] == "Changed"
    assert dict(harness.worlds.worlds[0].spec.active) == {"toy_survey": 2}


async def test_a_revision_that_is_not_the_current_one_is_a_conflict(
    harness: PreviewHarness,
) -> None:
    revision = await _make_draft(harness)

    result = await harness.previews.create(_draft(revision=revision + 1), actor=ACTOR)

    assert isinstance(result, Conflict)
    assert harness.worlds.worlds == []


async def test_an_invalid_draft_is_refused_before_any_world_opens(
    harness: PreviewHarness,
) -> None:
    await _make_draft(harness)
    draft = await harness.services.drafts.get("toy_survey")
    assert draft is not None
    await harness.services.drafts.save(
        "toy_survey",
        spec={**draft.spec, "entry": "nowhere"},
        layout=None,
        scenarios=(),
        expected_revision=draft.revision,
        actor=ACTOR,
    )

    result = await harness.previews.create(_draft(), actor=ACTOR)

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.INVALID
    assert result.diagnostics
    assert harness.worlds.worlds == []


async def test_a_start_intent_the_target_does_not_serve_is_not_previewable(
    harness: PreviewHarness,
) -> None:
    result = await harness.previews.create(_version(start_intent="NOPE"), actor=ACTOR)

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.NOT_PREVIEWABLE


async def test_a_refusing_world_is_a_refusal_and_a_world_refusing_start_is_closed(
    harness: PreviewHarness,
) -> None:
    harness.worlds.refuse_start = "no such intent"

    result = await harness.previews.create(_version(), actor=ACTOR)

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.NOT_PREVIEWABLE
    assert harness.worlds.worlds[0].closed
    assert len(harness.previews._sessions) == 0


# --- staleness --------------------------------------------------------------------------


async def test_a_draft_preview_goes_stale_after_a_save_and_after_a_delete(
    harness: PreviewHarness,
) -> None:
    revision = await _make_draft(harness)
    started = await _started(harness, _draft())
    preview_id = started.view.session.preview_id

    fresh = await harness.previews.get(preview_id)
    saved_revision = await _save(harness, title="Again")
    after_save = await harness.previews.get(preview_id)
    await harness.services.drafts.delete("toy_survey", actor=ACTOR)
    after_delete = await harness.previews.get(preview_id)

    assert isinstance(fresh, PreviewView)
    assert (fresh.stale, fresh.current_revision) == (False, revision)
    assert isinstance(after_save, PreviewView)
    assert (after_save.stale, after_save.current_revision) == (True, saved_revision)
    assert after_save.session.target.revision == revision
    assert isinstance(after_delete, PreviewView)
    assert (after_delete.stale, after_delete.current_revision) == (True, None)


# --- configuration and limits -------------------------------------------------------------


async def test_previews_are_refused_when_not_configured_or_without_a_model_key(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator, toy_dir: Path, env: ValidationEnv
) -> None:
    for settings, worlds in (
        (preview_settings(), None),
        (preview_settings(key=None), ScriptedWorlds()),
    ):
        container = build_container(
            settings, clock=frozen_clock, ids=seeded_ids, persistence="memory", configure_logs=False
        )
        assert (await import_dir(container, toy_dir, env)).ok
        registry = GraphRegistry()
        loader = build_graph_loader(container, registry, extension_hooks=[install])
        services = build_builder_services(
            container,
            registry,
            loader,
            checker=None,
            extension_hooks=[install],
            preview_worlds=worlds,
        )

        result = await services.previews.create(_version(), actor=ACTOR)

        assert isinstance(result, Refused)
        assert result.code is RefusalCode.REFUSED
        await container.aclose()


async def test_one_preview_past_the_cap_is_refused(
    keyed_container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    capped = build_container(
        preview_settings(builder=BuilderSettings(preview_max_sessions=2)),
        clock=keyed_container.clock,
        ids=keyed_container.ids,
        persistence="memory",
        configure_logs=False,
    )
    harness = await preview_harness(capped, toy_dir, env, None)
    try:
        await _started(harness, _version())
        second = await _started(harness, _version())
        third = await harness.previews.create(_version(), actor=ACTOR)
        assert isinstance(third, Refused)
        assert third.code is RefusalCode.PREVIEW_LIMIT

        await harness.previews.end(second.view.session.preview_id, actor=ACTOR)
        await _started(harness, _version())
    finally:
        await harness.previews.aclose()
        await capped.aclose()


async def test_turns_past_the_cap_are_refused_and_duplicates_do_not_count(
    keyed_container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    capped = build_container(
        preview_settings(builder=BuilderSettings(preview_max_turns=2)),
        clock=keyed_container.clock,
        ids=keyed_container.ids,
        persistence="memory",
        configure_logs=False,
    )
    harness = await preview_harness(capped, toy_dir, env, None)
    try:
        preview_id = (await _started(harness, _version())).view.session.preview_id
        send = harness.previews.send
        first = await send(preview_id, message_id="a", text="hi", button=None, after=None)
        again = await send(preview_id, message_id="a", text="hi", button=None, after=None)
        second = await send(preview_id, message_id="b", text="hi", button=None, after=None)
        third = await send(preview_id, message_id="c", text="hi", button=None, after=None)

        assert isinstance(first, PreviewTurn)
        assert isinstance(again, PreviewTurn)
        assert again.sent.duplicate
        assert isinstance(second, PreviewTurn)
        assert second.view.session.turns == 2
        assert isinstance(third, Refused)
        assert third.code is RefusalCode.PREVIEW_LIMIT
    finally:
        await harness.previews.aclose()
        await capped.aclose()


# --- lifetime ---------------------------------------------------------------------------


async def test_an_idle_preview_expires_on_the_injected_clock(
    harness: PreviewHarness, frozen_clock: FrozenClock
) -> None:
    kept = (await _started(harness, _version())).view.session.preview_id
    idle = (await _started(harness, _version())).view.session.preview_id
    ttl = harness.previews.limits.ttl

    frozen_clock.advance(ttl - timedelta(seconds=1))
    assert not isinstance(await harness.previews.messages(kept, after=None), Missing)
    frozen_clock.advance(timedelta(seconds=1))
    swept = await harness.previews.sweep()

    assert swept == 1
    assert isinstance(await harness.previews.get(idle), Missing)
    assert harness.worlds.worlds[1].closed
    assert isinstance(await harness.previews.get(kept), PreviewView)
    frozen_clock.advance(ttl)
    assert isinstance(await harness.previews.get(kept), Missing)
    assert harness.worlds.worlds[0].closed


async def test_shutdown_closes_every_world_and_refuses_late_creates(
    harness: PreviewHarness,
) -> None:
    await _started(harness, _version())

    await harness.previews.aclose()
    late = await harness.previews.create(_version(), actor=ACTOR)

    assert harness.worlds.worlds[0].closed
    assert isinstance(late, Refused)
    assert len(harness.previews._sessions) == 0


async def test_end_closes_the_world_and_the_id_is_gone(harness: PreviewHarness) -> None:
    preview_id = (await _started(harness, _version())).view.session.preview_id

    ended = await harness.previews.end(preview_id, actor=ACTOR)

    assert ended == preview_id
    assert harness.worlds.worlds[0].closed
    assert isinstance(await harness.previews.end(preview_id, actor=ACTOR), Missing)
    assert isinstance(await harness.previews.messages(PreviewId(preview_id), after=None), Missing)


async def test_actions_reach_the_world_and_the_clock_bounds_hold(
    harness: PreviewHarness,
) -> None:
    preview_id = (await _started(harness, _version())).view.session.preview_id
    previews = harness.previews

    await previews.open_conversation(preview_id, new=True)
    posted = await previews.post_event(
        preview_id, source="payment", key=None, status="PAID", after=None
    )
    refused = await previews.post_event(
        preview_id, source="nope", key=None, status="PAID", after=None
    )
    moved = await previews.advance(preview_id, by=timedelta(minutes=15), after=None)
    backwards = await previews.advance(preview_id, by=timedelta(0), after=None)
    report = await previews.traversal(preview_id, TraversalId(UUID(int=99)))

    assert not isinstance(posted, Missing | Refused)
    assert isinstance(refused, Refused)
    assert not isinstance(moved, Missing | Refused)
    assert moved.clock_at == harness.worlds.worlds[0].spec.start_at + timedelta(minutes=15)
    assert isinstance(backwards, Refused)
    assert isinstance(report, Missing)
    assert harness.worlds.worlds[0].actions == [
        "start",
        "open:True",
        "event:payment:PAID:None",
        "event:nope:PAID:None",
        "advance",
    ]


# --- isolation --------------------------------------------------------------------------


async def test_creating_and_using_previews_leaves_the_live_store_unchanged(
    harness: PreviewHarness,
) -> None:
    """No row of the live store is written (traversal, turn, tool_call,
    model_call, graph, graph_active, graph_event, ...), whatever the target. The one row a
    preview adds is its transcript, when it ends."""
    await _make_draft(harness, title="Changed")
    store = _store(harness.container)
    before = store.snapshot()
    registry_before = sorted(str(graph.ref) for graph in harness.registry)

    for request in (_version(), _draft()):
        started = await _started(harness, request)
        preview_id = started.view.session.preview_id
        await harness.previews.send(preview_id, message_id="m", text="hi", button=None, after=None)
        await harness.previews.advance(preview_id, by=timedelta(hours=1), after=None)
        await harness.previews.get(preview_id)
        await harness.previews.end(preview_id, actor=ACTOR)

    after = store.snapshot()
    transcripts = after.pop("engine.test_chat_transcript")
    assert len(transcripts) == 2
    assert {name: rows for name, rows in after.items() if rows} == {
        name: rows for name, rows in before.items() if rows
    }
    assert sorted(str(graph.ref) for graph in harness.registry) == registry_before
