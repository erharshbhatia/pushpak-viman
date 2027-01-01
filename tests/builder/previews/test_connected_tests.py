"""Explicit connected-mode routing, rejected controls, and drafts driven against an in-process\nstand-in for the live API; no provider or model calls."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest

from engine.application.builder.ports import PreviewOptions
from engine.bootstrap import Container, build_engine_api
from engine.conversation.reader import Attempt, Read, ReadingRequest
from engine.conversation.reading import Answer, AnswerKind, Reading
from engine.domain.clock import Clock
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import create_builder_router
from engine.graph.linter.context import ValidationEnv
from engine.graph.loader import load_graph_dir
from engine.response.composer_types import ButtonPayload
from engine.tools.sdk import Connector, OperationSpec
from simulator.connected import ConnectedBackendWorlds
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX
from tests.builder.previews.conftest import ScriptedWorlds, preview_harness
from tests.reserve.backend import Fault, ReserveBackend
from tests.reserve.connector import ReserveConnector
from tests.reserve.extension import HOOK


class WholeMessageAnswers:
    """Reads every typed message as the whole answer to the pending question: a constructed
    reading, so these tests make no model call."""

    async def read(self, request: ReadingRequest) -> Read:
        answer = Answer(
            kind=AnswerKind.VALUE, value=request.text, whole_message=True, confidence=1.0
        )
        attempt = Attempt(model_id="constructed", position=0, ms=0, model_calls=0)
        return Read(reading=Reading(answer=answer), attempts=(attempt,))


PATH = f"{PREFIX}/previews"
DRAFTS = Path(__file__).parents[2] / "fixtures" / "connected_drafts"
TARGET = {"kind": "version", "graph_id": "toy_survey", "version": 1}


@pytest.fixture
async def connected_api(
    keyed_container: Container,
    toy_dir: Path,
    env: ValidationEnv,
) -> AsyncIterator[tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds]]:
    mock, connected = ScriptedWorlds(), ScriptedWorlds()
    harness = await preview_harness(keyed_container, toy_dir, env, mock, connected=connected)
    app = create_api_app([create_builder_router(harness.services)])
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url=BASE,
            headers=CLIENT_HEADERS,
        ) as client:
            yield client, mock, connected
    finally:
        await harness.previews.aclose()


async def test_default_mode_never_opens_a_connected_adapter(
    connected_api: tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds],
) -> None:
    client, mock, connected = connected_api
    result = await client.post(PATH, json={"target": TARGET})
    assert result.status_code == 201
    assert result.json()["session"]["mode"] == "preview"
    assert len(mock.worlds) == 1
    assert connected.worlds == []
    options = (await client.get(f"{PATH}/options")).json()
    assert options["configured"] is True
    assert options["connected_configured"] is True
    assert options["connected_tools"] == []


async def test_connected_options_expose_adapter_supported_tools(
    connected_api: tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds],
) -> None:
    client, _, connected = connected_api
    connected.offered = PreviewOptions(
        channels=("web",), supported_tools=("sample.read", "sample.write")
    )
    options = (await client.get(f"{PATH}/options")).json()
    assert options["connected_channels"] == ["web"]
    assert options["connected_tools"] == ["sample.read", "sample.write"]
    assert connected.worlds == []


async def test_explicit_mode_is_returned_on_create_read_list_and_turn(
    connected_api: tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds],
) -> None:
    client, mock, connected = connected_api
    result = await client.post(
        PATH,
        json={
            "target": TARGET,
            "mode": "connected",
            "user_key": "manual-customer",
        },
    )
    assert result.status_code == 201, result.text
    data = result.json()
    path = f"{PATH}/{data['preview_id']}"
    assert data["session"]["mode"] == "connected"
    assert (await client.get(path)).json()["mode"] == "connected"
    assert (await client.get(PATH)).json()["items"][0]["mode"] == "connected"
    turn = await client.post(f"{path}/turns", json={"message_id": "turn1", "text": "hello"})
    assert turn.json()["session"]["mode"] == "connected"
    assert mock.worlds == []
    assert len(connected.worlds) == 1


@pytest.mark.parametrize(
    ("control", "body"),
    [
        ("clock", {"advance": "1h"}),
        ("events", {"source": "renewal", "status": "APPROVED"}),
    ],
)
async def test_connected_controls_are_refused_before_the_world_is_called(
    connected_api: tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds],
    control: str,
    body: dict[str, str],
) -> None:
    client, _, connected = connected_api
    created = await client.post(
        PATH,
        json={
            "target": TARGET,
            "mode": "connected",
            "user_key": "manual-customer",
        },
    )
    path = f"{PATH}/{created.json()['preview_id']}"
    before = list(connected.worlds[0].actions)
    refused = await client.post(f"{path}/{control}", json=body)
    assert refused.status_code == 422, refused.text
    assert connected.worlds[0].actions == before


@pytest.mark.parametrize(
    "extra", [{}, {"user_key": " "}, {"fixture": "anything", "user_key": "key"}]
)
async def test_connected_creation_requires_explicit_contact_and_refuses_fixtures(
    connected_api: tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds],
    extra: dict[str, str],
) -> None:
    client, mock, connected = connected_api
    result = await client.post(PATH, json={"target": TARGET, "mode": "connected", **extra})
    assert result.status_code == 422, result.text
    assert mock.worlds == connected.worlds == []


async def test_connected_mode_is_unavailable_by_default(
    keyed_container: Container,
    toy_dir: Path,
    env: ValidationEnv,
) -> None:
    mock = ScriptedWorlds()
    harness = await preview_harness(keyed_container, toy_dir, env, mock)
    app = create_api_app([create_builder_router(harness.services)])
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url=BASE,
            headers=CLIENT_HEADERS,
        ) as client:
            options = (await client.get(f"{PATH}/options")).json()
            assert options["connected_configured"] is False
            result = await client.post(
                PATH,
                json={
                    "target": TARGET,
                    "mode": "connected",
                    "user_key": "manual-customer",
                },
            )
            assert result.status_code == 422
            assert mock.worlds == []
    finally:
        await harness.previews.aclose()


@pytest.mark.parametrize("extra", [{"backend_url": "http://invalid"}, {"mode": "live"}])
async def test_request_cannot_select_an_endpoint_or_an_unrecognized_mode(
    connected_api: tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds],
    extra: dict[str, str],
) -> None:
    client, mock, connected = connected_api
    result = await client.post(PATH, json={"target": TARGET, **extra})
    assert result.status_code == 422
    assert mock.worlds == connected.worlds == []


async def test_invalid_drafts_remain_mock_previewable_but_cannot_call_a_connected_backend(
    connected_api: tuple[httpx.AsyncClient, ScriptedWorlds, ScriptedWorlds],
) -> None:
    client, mock, connected = connected_api
    created = await client.post(
        f"{PREFIX}/drafts",
        json={
            "graph_id": "toy_survey",
            "kind": "ROOT",
            "from_version": 1,
        },
    )
    assert created.status_code == 201
    draft = (await client.get(f"{PREFIX}/drafts/toy_survey")).json()
    draft["spec"]["nodes"]["greet"]["edges"]["next"] = "missing-node"
    saved = await client.put(
        f"{PREFIX}/drafts/toy_survey",
        json={
            "spec": draft["spec"],
            "scenarios": [],
        },
        headers={"If-Match": '"1"'},
    )
    assert saved.status_code == 200
    target = {"kind": "draft", "graph_id": "toy_survey"}
    preview = await client.post(PATH, json={"target": target})
    assert preview.status_code == 201, preview.text
    refused = await client.post(
        PATH,
        json={
            "target": target,
            "mode": "connected",
            "user_key": "manual-customer",
        },
    )
    assert refused.status_code == 422, refused.text
    assert len(mock.worlds) == 1
    assert connected.worlds == []


class LiveReserve:
    """The tenant's real API as a connected test sees it: the simulator loads nothing into it."""

    def __init__(self, backend: ReserveBackend) -> None:
        self.backend = backend

    def operation_specs(self) -> Sequence[OperationSpec]:
        return ReserveConnector.operation_specs()

    def connect(
        self, *, clock: Clock, transport: httpx.AsyncBaseTransport | None = None
    ) -> Connector:
        return ReserveConnector(self.backend)


@asynccontextmanager
async def _connected_draft(
    live: Container, backend: ReserveBackend, graph_id: str
) -> AsyncIterator[tuple[httpx.AsyncClient, str]]:
    """The draft saved from `tests/fixtures/connected_drafts` and opened in connected mode."""
    connected = ConnectedBackendWorlds(
        settings=live.settings,
        backend=LiveReserve(backend),
        extension_hook=HOOK,
        reader=WholeMessageAnswers(),
    )
    app = build_engine_api(live, preview_worlds=ScriptedWorlds(), connected_test_worlds=connected)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app),
        base_url=BASE,
        headers=CLIENT_HEADERS,
    ) as client:
        created = await client.post(
            f"{PREFIX}/drafts", json={"graph_id": graph_id, "kind": "SUBGRAPH"}
        )
        assert created.status_code == 201, created.text
        loaded = load_graph_dir(DRAFTS / graph_id)
        assert not isinstance(loaded, list), loaded
        saved = await client.put(
            f"{PREFIX}/drafts/{graph_id}",
            json={"spec": loaded.data, "scenarios": []},
            headers={"If-Match": '"1"'},
        )
        assert saved.status_code == 200, saved.text
        started = await client.post(
            PATH,
            json={
                "target": {"kind": "draft", "graph_id": graph_id},
                "mode": "connected",
                "user_key": "manual-test-contact",
                "inputs": {},
            },
        )
        assert started.status_code == 201, started.text
        session = started.json()["session"]
        assert {"emergency@1", "handoff@1"} <= set(session["world"]["graphs"])
        assert session["mode"] == "connected"
        assert session["model_calls"] == 0
        assert backend.calls == []
        path = f"{PATH}/{session['preview_id']}"
        yield client, path
        assert (await client.delete(path)).status_code == 200


async def _say(client: httpx.AsyncClient, path: str, message_id: str, text: str) -> Any:
    turn = await client.post(f"{path}/turns", json={"message_id": message_id, "text": text})
    assert turn.status_code == 200, turn.text
    return turn.json()


async def _press(client: httpx.AsyncClient, path: str, feed: Any, option: str) -> Any:
    choice = next(
        choice["payload"]
        for message in feed["messages"]
        for choice in message["choices"]
        if (payload := ButtonPayload.decode(choice["payload"])) and payload.option_id == option
    )
    turn = await client.post(
        f"{path}/turns", json={"message_id": f"press-{option}", "button": choice}
    )
    assert turn.status_code == 200, turn.text
    return turn.json()


def _finished(feed: Any, outcome: str) -> bool:
    return any(f"finished with outcome {outcome}" in (m["text"] or "") for m in feed["messages"])


async def test_a_draft_reads_from_the_connected_backend(live: Container) -> None:
    backend = ReserveBackend(live.clock)
    async with _connected_draft(live, backend, "account_lookup") as (client, path):
        final = await _say(client, path, "account", "acct-1001")

        assert [tool for tool, _ in backend.calls] == ["accounts.get"]
        assert _finished(final, "LOOKED_UP"), final


async def test_a_connected_write_waits_for_consent(live: Container) -> None:
    backend = ReserveBackend(live.clock)
    async with _connected_draft(live, backend, "ticket_with_note") as (client, path):
        asked = await _say(client, path, "account", "acct-1001")
        assert backend.calls == []
        final = await _press(client, path, asked, "no")

        assert backend.calls == []
        assert _finished(final, "CANCELLED"), final


async def test_an_uncertain_connected_write_is_replayed_only_under_its_own_key(
    live: Container,
) -> None:
    backend = ReserveBackend(live.clock, faults=[Fault("tickets.create", "timeout", times=9)])
    async with _connected_draft(live, backend, "ticket_with_note") as (client, path):
        asked = await _say(client, path, "account", "acct-1001")
        final = await _press(client, path, asked, "yes")

        first, replay = backend.writes
        assert first == replay
        assert first.key
        again = await _press(client, path, asked, "yes")  # the same message, delivered twice
        assert len(backend.writes) == 2, again
        assert _finished(final, "NOT_SAVED"), final


@pytest.mark.parametrize(("refusals", "outcome"), [(0, "SAVED"), (1, "SAVED"), (2, "NOT_SAVED")])
async def test_each_new_answer_is_a_new_connected_write(
    live: Container, refusals: int, outcome: str
) -> None:
    backend = ReserveBackend(live.clock)
    if refusals:
        refused = Fault("feedback.save", "business_error.CLOSED", times=refusals)
        backend.faults.append(refused)
    async with _connected_draft(live, backend, "ticket_with_note") as (client, path):
        asked = await _say(client, path, "account", "acct-1001")
        await _press(client, path, asked, "yes")
        assert [write.tool for write in backend.writes] == ["tickets.create"]
        await _press(client, path, asked, "yes")  # the same message, delivered twice
        assert len(backend.writes) == 1

        final = await _say(client, path, "note-1", "The link drops every hour")
        assert len(backend.writes) == 2
        ticket, note = backend.writes
        assert ticket.conversation_id
        assert ticket.conversation_id == note.conversation_id
        if refusals:
            assert "finished with outcome" not in str(final["messages"])
            final = await _say(client, path, "note-2", "The link drops every hour")
            assert len(backend.writes) == 3
            # A new customer answer is a new attempt, even with the same words.
            assert backend.writes[2].request == note.request
            assert backend.writes[2].key != note.key
        last = f"note-{2 if refusals else 1}"
        writes = len(backend.writes)
        await _say(client, path, last, "The link drops every hour")  # delivered twice
        await client.get(f"{path}/messages")
        assert len(backend.writes) == writes
        assert _finished(final, outcome), final
