"""The preview API says why a traversal stopped (`failure`, in plain words, on the
session and on the feed of the action that caused it), described test customers and labelled
mock events in `/previews/options`, and the optional event key."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest

from engine.application.builder.ports import (
    CustomerOption,
    EventSourceOption,
    FailedVisit,
    FixtureOption,
    PreviewOptions,
)
from engine.application.builder.preview_failures import FailureCode, explain, failed_visit
from engine.bootstrap import Container
from engine.domain.traversal import Frame, Traversal, TraversalId, TraversalStatus
from engine.domain.visit import NodeVisit, VisitStatus
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import create_builder_router
from engine.graph.linter.context import ValidationEnv
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX
from tests.builder.previews.conftest import PreviewHarness, ScriptedWorlds, preview_harness

PREVIEWS = f"{PREFIX}/previews"
VERSION = {"target": {"kind": "version", "graph_id": "toy_survey", "version": 1}}
AT = datetime(2026, 9, 27, 9, 40, tzinfo=UTC)
TRAVERSAL = UUID(int=42)

RENDER_REASON = (
    "response 'tell_update' could not be rendered: UndefinedError: 'dict object' has no "
    "attribute 'status'"
)


def failed(node_type: str = "RESPOND", reason: str = RENDER_REASON) -> FailedVisit:
    return FailedVisit(
        traversal_id=TRAVERSAL,
        graph="toy_survey@1",
        node_id="tell_update",
        node_type=node_type,
        reason=reason,
        at=AT,
    )


# --- plain words ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("node_type", "reason", "code", "says"),
    [
        ("RESPOND", RENDER_REASON, FailureCode.MESSAGE_NOT_WRITTEN,
         "The message could not be written: it reads “status”, which has no value here."),
        ("CHOOSE", "prompt 'ask' could not be rendered: UndefinedError: 'name' is undefined",
         FailureCode.MESSAGE_NOT_WRITTEN, "The question could not be written: it reads “name”"),
        ("CHOOSE", "option label 'x' could not be rendered: TypeError: bad",
         FailureCode.MESSAGE_NOT_WRITTEN, "The button label could not be written: its wording"),
        ("INFORM", "response 'r' could not be rendered: response 'r' has no text for hi/web",
         FailureCode.MESSAGE_NOT_WRITTEN, "it has no text for this language or channel"),
        ("FAIL", "customer not eligible", FailureCode.ENDED_WITH_PROBLEM,
         "The workflow ended here with a problem: customer not eligible"),
        ("FETCH", "FETCH node 'x' needs a tool gateway (none is wired)", FailureCode.NO_SYSTEM,
         "No system is connected"),
        ("WAIT_TIMER", "WAIT_TIMER cannot accept a EVENT signal", FailureCode.UNEXPECTED_SIGNAL,
         "woken by something it cannot handle"),
        ("SUBGRAPH", "graph sub@2 is not registered", FailureCode.PART_MISSING,
         "reusable part"),
        ("CHOOSE", "CHOOSE options are UNKNOWN or not a list", FailureCode.VALUE_MISSING,
         "had no usable value"),
        ("SET", "ZeroDivisionError: boom", FailureCode.ENGINE_ERROR, "Something went wrong"),
    ],
)  # fmt: skip
def test_a_failure_is_explained_in_plain_words(
    node_type: str, reason: str, code: FailureCode, says: str
) -> None:
    explained = explain(failed(node_type, reason))

    assert explained.reason_code is code
    assert says in explained.message
    assert explained.detail == reason
    assert (explained.node_id, explained.graph) == ("tell_update", "toy_survey@1")


def _traversal(status: TraversalStatus) -> Traversal:
    return Traversal(
        id=TraversalId(TRAVERSAL),
        tenant_id="t",
        case_id=UUID(int=1),  # type: ignore[arg-type]
        graph_id="main",
        graph_version=1,
        status=status,
        frames=(Frame(graph_id="main", graph_version=1, cursor="tell"),),
        version=3,
        created_at=AT,
        updated_at=AT,
        completed_at=AT,
    )


def _visit(seq: int, status: VisitStatus, reason: str | None = None) -> NodeVisit:
    return NodeVisit(
        traversal_id=TRAVERSAL,
        visit_seq=seq,
        tenant_id="t",
        frame_depth=1,
        graph_id="sub",
        graph_version=2,
        node_id=f"n{seq}",
        node_type="RESPOND",
        status=status,
        edge_label=None,
        to_node_id=None,
        result={"outcome": None, "reason": reason},
        started_at=AT,
        ended_at=AT,
    )


def test_the_failing_visit_names_the_node_and_its_graph() -> None:
    visits = [_visit(1, VisitStatus.COMPLETED), _visit(2, VisitStatus.FAILED, "boom")]

    found = failed_visit(_traversal(TraversalStatus.FAILED), visits)

    assert found is not None
    assert (found.node_id, found.graph, found.reason) == ("n2", "sub@2", "boom")
    assert failed_visit(_traversal(TraversalStatus.COMPLETED), visits) is None
    bare = failed_visit(_traversal(TraversalStatus.FAILED), [])
    assert bare is not None
    assert (bare.node_id, bare.reason) == ("tell", "")


# --- on the API ----------------------------------------------------------------------------


@pytest.fixture
async def previews(
    keyed_container: Container, toy_dir: Path, env: ValidationEnv, reserve_tenant: None
) -> AsyncIterator[tuple[httpx.AsyncClient, PreviewHarness]]:
    worlds = ScriptedWorlds(
        offered=PreviewOptions(
            channels=("web",),
            fixtures=(
                FixtureOption(
                    id="ticket_open",
                    title="No ticket, reason 1 …",
                    summary="Customer with an open ticket",
                    tools=("tickets.list",),
                ),
            ),
            customers=(
                CustomerOption(
                    fixture="ticket_open",
                    user_key="5550100102",
                    label="Northwind Labs",
                    summary="Customer with an open ticket",
                ),
            ),
            event_sources=(
                EventSourceOption(name="renewal", statuses=("PENDING",)),
                EventSourceOption(name="mock_only", statuses=("DONE",)),
            ),
        )
    )
    harness = await preview_harness(keyed_container, toy_dir, env, worlds)
    app = create_api_app([create_builder_router(harness.services)])
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
    ) as client:
        yield client, harness
    await harness.previews.aclose()


async def _create(client: httpx.AsyncClient) -> str:
    created = await client.post(PREVIEWS, json=VERSION)
    assert created.status_code == 201, created.text
    assert created.json()["failure"] is None
    assert created.json()["session"]["failure"] is None
    return f"{PREVIEWS}/{created.json()['preview_id']}"


async def test_a_failed_traversal_is_on_the_feed_of_its_action_and_on_the_session(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, harness = previews
    preview = await _create(client)
    world = harness.worlds.worlds[0]

    world.fail_next = failed()
    turn = (await client.post(f"{preview}/turns", json={"message_id": "m1", "text": "hi"})).json()
    later = (await client.get(f"{preview}/messages")).json()
    session = (await client.get(preview)).json()

    failure: dict[str, Any] = turn["failure"]
    assert failure == {
        "node_id": "tell_update",
        "reason_code": "MESSAGE_NOT_WRITTEN",
        "message": "The message could not be written: it reads “status”, which has no value here.",
        "graph": "toy_survey@1",
        "target_ref": "toy_survey@1",
        "node_type": "RESPOND",
        "traversal_id": str(TRAVERSAL),
        "detail": RENDER_REASON,
        "at": "2026-09-27T09:40:00Z",
    }
    assert turn["session"]["failure"] == failure
    assert later["failure"] is None  # only the action that caused it reports it
    assert session["failure"] == failure


async def test_an_event_failure_shows_on_the_event_feed(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, harness = previews
    preview = await _create(client)

    harness.worlds.worlds[0].fail_next = failed("FAIL", "no technician")
    event = await client.post(f"{preview}/events", json={"source": "payment", "status": "PAID"})

    assert event.status_code == 200
    assert event.json()["failure"]["reason_code"] == "ENDED_WITH_PROBLEM"
    # The key is optional: the world picks what the conversation waits on.
    assert harness.worlds.worlds[0].actions[-1] == "event:payment:PAID:None"


async def test_options_describe_test_customers_and_label_mock_events(
    previews: tuple[httpx.AsyncClient, PreviewHarness],
) -> None:
    client, _ = previews

    options = (await client.get(f"{PREVIEWS}/options")).json()

    assert options["fixtures"] == [
        {
            "id": "ticket_open",
            "title": "No ticket, reason 1 …",
            "summary": "Customer with an open ticket",
            "covers": {"intents": [], "tools": ["tickets.list"]},
        }
    ]
    assert options["customers"][0]["summary"] == "Customer with an open ticket"
    renewal, unknown = options["event_sources"]
    assert renewal == {
        "name": "renewal",
        "statuses": ["PENDING"],
        "title": "Renewal decisions",
        "payload_type": "reserve.RenewalEvent",
        "status_labels": {"PENDING": "Waiting for approval"},
    }
    assert unknown == {
        "name": "mock_only",
        "statuses": ["DONE"],
        "title": None,
        "payload_type": None,
        "status_labels": {},
    }
