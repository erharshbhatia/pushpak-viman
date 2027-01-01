"""Subgraph targets: the generated harness root with the author's
inputs, and `via` a stored caller that pins the target's world version.

The service cases use the toy graphs (`toy_rating@1` needs a `topic: string`) and the
scripted world; the end-to-end case runs `identify_account@1` through the harness root in a
real simulator world, by buttons.
"""

from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from engine.application.builder.preview_harness import (
    HARNESS_INTENT,
    cel_literal,
    input_literals,
)
from engine.application.builder.preview_targets import PreviewRequest
from engine.application.builder.previews import PreviewStarted
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.bootstrap import Container, build_engine_api
from engine.domain.graph_record import GraphKindName, GraphStatus
from engine.domain.preview import DraftTarget, VersionTarget
from engine.graph.spec.common import FieldSpec
from engine.response.composer_types import ButtonPayload
from engine.settings import ModelSettings
from simulator.preview import SimulatorPreviewWorlds
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX
from tests.builder.checks.conftest import ScriptedChecker
from tests.builder.conftest import renamed, store_document, toy_document
from tests.builder.previews.conftest import ACTOR, PreviewHarness

RATING = VersionTarget(graph_id="toy_rating", version=1)


async def _create(harness: PreviewHarness, request: PreviewRequest) -> PreviewStarted | Any:
    return await harness.previews.create(request, actor=ACTOR)


@pytest.mark.parametrize(
    ("type_name", "value", "literal"),
    [
        ("string", 'say "hi"', '"say \\"hi\\""'),
        ("int", 3, "3"),
        ("int", True, None),
        ("bool", False, "false"),
        ("decimal", "12.50", "12.50"),
        ("decimal", "nan", None),
        ("enum[L0, L1]", "L1", '"L1"'),
        ("enum[L0, L1]", "L9", None),
        ("list<int>", [1, 2], "[1, 2]"),
        ("list<int>", [1, "x"], None),
        ("vendor.Account", {"id": "1", "ok": True}, '{"id": "1", "ok": true}'),
        ("string", 5, None),
        ("duration", "15m", '"15m"'),
        ("duration", "soon", None),
        ("map<string, int>", {"a": 1}, '{"a": 1}'),
        ("map<string, int>", {"a": "x"}, None),
        ("local.Thing", {"x": float("nan")}, None),
    ],
)
def test_inputs_become_typed_cel_literals(type_name: str, value: Any, literal: str | None) -> None:
    assert cel_literal(type_name, value) == literal


def test_missing_unknown_and_mistyped_inputs_are_not_previewable() -> None:
    declared = {"topic": FieldSpec(type="string"), "note": FieldSpec(type="string", required=False)}

    missing = input_literals(declared, {})
    unknown = input_literals(declared, {"topic": "x", "colour": "red"})
    mistyped = input_literals(declared, {"topic": 4})
    fine = input_literals(declared, {"topic": "the survey"})

    for refused in (missing, unknown, mistyped):
        assert isinstance(refused, Refused)
        assert refused.code is RefusalCode.NOT_PREVIEWABLE
    assert isinstance(missing, Refused)
    assert "'topic'" in missing.reason
    assert fine == {"topic": '"the survey"'}


async def test_a_subgraph_version_runs_through_the_harness_root(harness: PreviewHarness) -> None:
    started = await _create(harness, PreviewRequest(target=RATING, inputs={"topic": "the survey"}))

    assert isinstance(started, PreviewStarted), started
    [world] = harness.worlds.worlds
    assert dict(world.spec.active) == {"preview_harness": 1}
    assert world.spec.start_intent == HARNESS_INTENT
    assert world.spec.installed_as == "toy_rating@1"
    harness_row = next(r for r in world.spec.rows if r.graph_id == "preview_harness")
    nodes = harness_row.spec["nodes"]
    assert isinstance(nodes, dict)
    run = nodes["run"]
    assert isinstance(run, dict)
    assert (run["graph"], run["input"]) == ("toy_rating@1", {"topic": '"the survey"'})
    assert started.view.session.harness == "preview_harness@1"
    assert started.view.session.target.graph_kind is GraphKindName.SUBGRAPH


async def test_a_subgraph_without_its_required_input_is_not_previewable(
    harness: PreviewHarness,
) -> None:
    result = await _create(harness, PreviewRequest(target=RATING))

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.NOT_PREVIEWABLE
    assert "topic" in result.reason
    assert harness.worlds.worlds == []


async def test_a_retired_caller_is_refused(harness: PreviewHarness) -> None:
    survey = toy_document("toy_survey@1")
    renamed(survey, "toy_survey", version=2)
    await store_document(harness.container, survey, status=GraphStatus.RETIRED)

    result = await _create(harness, PreviewRequest(target=RATING, via="toy_survey@2"))

    assert isinstance(result, Refused)
    assert result.code is RefusalCode.NOT_PREVIEWABLE
    assert "retired" in result.reason


async def test_inputs_or_via_on_a_root_target_are_refused(harness: PreviewHarness) -> None:
    root = VersionTarget(graph_id="toy_survey", version=1)

    with_inputs = await _create(harness, PreviewRequest(target=root, inputs={"x": 1}))
    with_via = await _create(harness, PreviewRequest(target=root, via="toy_survey@1"))

    for refused in (with_inputs, with_via):
        assert isinstance(refused, Refused)
        assert refused.code is RefusalCode.NOT_PREVIEWABLE


async def test_a_subgraph_runs_via_a_caller_that_pins_it(harness: PreviewHarness) -> None:
    started = await _create(harness, PreviewRequest(target=RATING, via="toy_survey@1"))
    wrong = await _create(harness, PreviewRequest(target=RATING, via="toy_rating@1"))
    absent = await _create(harness, PreviewRequest(target=RATING, via="toy_survey@7"))

    assert isinstance(started, PreviewStarted), started
    assert dict(harness.worlds.worlds[0].spec.active) == {"toy_survey": 1}
    assert harness.worlds.worlds[0].spec.start_intent == "toy_survey"
    assert started.view.session.via == "toy_survey@1"
    for refused in (wrong, absent):
        assert isinstance(refused, Refused)
        assert refused.code is RefusalCode.NOT_PREVIEWABLE


async def test_a_subgraph_draft_stands_in_for_its_base_version_under_its_caller(
    harness: PreviewHarness,
) -> None:
    created = await harness.services.drafts.create(
        "toy_rating", kind=GraphKindName.SUBGRAPH, from_version=1, actor=ACTOR
    )
    assert not isinstance(created, Missing | Refused)

    started = await _create(
        harness,
        PreviewRequest(target=DraftTarget(graph_id="toy_rating"), via="toy_survey@1"),
    )

    assert isinstance(started, PreviewStarted), started
    assert started.view.session.target.installed_as == "toy_rating@1"
    assert started.view.session.target.target_ref == "toy_rating@draft:1"
    rows = harness.worlds.worlds[0].spec.rows
    assert [r.published_by for r in rows if r.graph_id == "toy_rating"] == ["preview"]


# --- end to end ------------------------------------------------------------------------------


@pytest.fixture
async def client(live: Container) -> AsyncIterator[httpx.AsyncClient]:
    worlds = SimulatorPreviewWorlds(models=ModelSettings(google_api_key=None))
    app = build_engine_api(live, checker=ScriptedChecker(), preview_worlds=worlds)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
        ) as http,
    ):
        yield http


async def test_identify_account_runs_through_the_harness_in_a_real_world(
    client: httpx.AsyncClient,
) -> None:
    created = await client.post(
        f"{PREFIX}/previews",
        json={
            "target": {"kind": "version", "graph_id": "identify_account", "version": 1},
            "fixture": "one_account_one_due",
            "inputs": {"purpose": "RENEW_RESERVATION"},
        },
    )
    assert created.status_code == 201, created.text
    feed = created.json()
    yes = next(
        choice["payload"]
        for message in feed["messages"]
        for choice in message["choices"]
        if (payload := ButtonPayload.decode(choice["payload"])) and payload.option_id == "yes"
    )

    turn = await client.post(
        f"{PREFIX}/previews/{feed['preview_id']}/turns",
        json={"message_id": "m1", "button": yes},
    )

    texts = [m["text"] for m in turn.json()["messages"]]
    assert any(
        "Preview: identify_account@1 finished with outcome IDENTIFIED." in (t or "") for t in texts
    ), texts
    assert feed["session"]["world"]["active"] == ["preview_harness@1"]
    # The harness ends with the subgraph's own outcome.
    traversal_id = next(
        m["meta"]["traversal_id"]
        for m in turn.json()["messages"]
        if (m.get("meta") or {}).get("traversal_id")
    )
    report = await client.get(f"{PREFIX}/previews/{feed['preview_id']}/traversals/{traversal_id}")
    assert report.json()["traversal"]["outcome"] == "IDENTIFIED", report.json()["traversal"]
