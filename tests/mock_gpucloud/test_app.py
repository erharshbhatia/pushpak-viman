"""The mock API: fixtures, the control API, faults, the clock and signed callbacks."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

import httpx
import pytest
from fastapi import FastAPI

from connectors_gpucloud.settings import MOCK_API_TOKEN
from engine.domain.clock import FrozenClock
from engine.events.signature import is_valid_signature
from mock_gpucloud.app import create_app
from mock_gpucloud.config import MockSettings
from mock_gpucloud.fixtures import bundled_ids, load_bundled

HEALTH = "/v1/accounts/AK-1006/instances/gpu-ara-02/health"
RESTART = "/v1/accounts/AK-1006/instances/gpu-ara-02/restart"
AUTH = {"Authorization": f"Bearer {MOCK_API_TOKEN}"}
CUSTOMER = {"X-Customer-Contact": "5550100006"}
FIXTURES = [
    "hardware_fault",
    "healthy",
    "multi_instance",
    "overheating",
    "quota_reached",
    "region_incident",
]


@dataclass
class Engine:
    """Stands in for the engine's webhook endpoint."""

    requests: list[httpx.Request] = field(default_factory=list)

    async def receive(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200)


@pytest.fixture
def engine() -> Engine:
    return Engine()


@pytest.fixture
def settings() -> MockSettings:
    return MockSettings(_env_file=None, restart_finishes_after_s=None, timeout_hang_s=0)


@pytest.fixture
async def app(
    settings: MockSettings, engine: Engine, frozen_clock: FrozenClock
) -> AsyncIterator[FastAPI]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(engine.receive)) as outgoing:
        yield create_app(settings, clock=frozen_clock, http_client=outgoing)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1:8081",
        headers={**AUTH, **CUSTOMER},
    ) as client:
        yield client


async def restart(client: httpx.AsyncClient, key: str = "k1") -> str:
    reply = await client.post(
        RESTART, json={"reason": "It hangs"}, headers={"Idempotency-Key": key}
    )
    assert reply.status_code == 202, reply.text
    return str(reply.json()["data"]["operation_id"])


def test_the_bundled_fixtures_are_synthetic() -> None:
    assert bundled_ids() == FIXTURES
    accounts = [c.account for fixture in load_bundled(["all"]) for c in fixture.customers]
    assert all(account.email.endswith("@example.com") for account in accounts)
    assert all(account.phone.startswith("555") for account in accounts)


async def test_the_api_needs_its_token(client: httpx.AsyncClient) -> None:
    reply = await client.get("/v1/incidents", headers={"Authorization": "Bearer wrong"})
    assert reply.status_code == 401
    assert reply.json()["error"]["code"] == "UNAUTHORIZED"


async def test_a_bad_request_names_fields_not_values(client: httpx.AsyncClient) -> None:
    reply = await client.post(
        "/v1/accounts/AK-1001/tickets",
        json={"category": "HARDWARE", "subject": "s", "details": "private words", "x": 1},
        headers={"Idempotency-Key": "k", "X-Customer-Contact": "5550100001"},
    )
    assert reply.status_code == 400
    assert reply.json()["error"]["message"] == "Invalid: x"
    no_key = await client.post(RESTART, json={"reason": "r"})
    assert no_key.status_code == 400


async def test_a_restart_that_clears_errors_ends_with_a_signed_callback(
    client: httpx.AsyncClient, engine: Engine, settings: MockSettings
) -> None:
    operation = await restart(client)
    assert (await client.get(HEALTH)).json()["data"]["status"] == "RESTARTING"

    body = {"status": "SUCCEEDED", "copies": 2}
    sent = await client.post(f"/_control/operation/{operation}", json=body)
    assert [row["status_code"] for row in sent.json()] == [200, 200]

    first, second = engine.requests
    assert first.url.path == "/v1/webhooks/instance_operation"
    signature = first.headers["X-Signature-256"]
    assert is_valid_signature(settings.callback_secret, first.content, signature)
    assert first.content == second.content  # one event id for every delivery
    assert json.loads(first.content)["status"] == "SUCCEEDED"

    health = (await client.get(HEALTH)).json()["data"]
    assert (health["status"], health["xid_error_count"]) == ("RUNNING", 0)
    changed = await client.post(f"/_control/operation/{operation}", json={"status": "FAILED"})
    assert changed.status_code == 409


async def test_a_failed_restart_leaves_the_instance_as_it_was(client: httpx.AsyncClient) -> None:
    operation = await restart(client)
    await client.post(
        f"/_control/operation/{operation}", json={"status": "FAILED", "detail": "Host is down"}
    )
    health = (await client.get(HEALTH)).json()["data"]
    assert (health["status"], health["xid_error_count"]) == ("DEGRADED", 1)


async def test_a_live_demo_restart_finishes_by_itself(
    engine: Engine, frozen_clock: FrozenClock
) -> None:
    settings = MockSettings(_env_file=None, restart_finishes_after_s=0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(engine.receive)) as outgoing:
        app = create_app(settings, clock=frozen_clock, http_client=outgoing)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8081",
            headers={**AUTH, **CUSTOMER},
        ) as client:
            await restart(client)
            await restart(client)  # the same key starts nothing new
            for _ in range(20):
                if (await client.get("/_control/state")).json()["deliveries"]:
                    break
        await app.state.services.sender.aclose()
    assert len(engine.requests) == 1


async def test_loading_a_fixture_resets_everything(client: httpx.AsyncClient) -> None:
    await restart(client)
    await client.post("/_control/clock", json={"seconds": 600})
    loaded = await client.post("/_control/scenario", json={"ids": ["overheating"]})
    assert loaded.json()["loaded"] == ["overheating"]
    state = (await client.get("/_control/state")).json()
    assert state["operations"] == []
    assert state["now"] == "2026-09-27T09:30:00Z"
    customers = (await client.get("/_control/customers")).json()
    assert [row["account_id"] for row in customers] == ["AK-1002"]


async def test_an_inline_fixture_changes_a_bundled_one(client: httpx.AsyncClient) -> None:
    fixture = {"base": "region_incident", "data": {"id": "calm", "incidents": []}}
    loaded = await client.post("/_control/scenario", json={"fixtures": [fixture]})
    assert loaded.json()["loaded"] == ["calm"]
    assert (await client.get("/v1/incidents")).json()["data"] == []


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"ids": ["nope"]}, 404),
        ({}, 422),
        ({"fixtures": [{"base": "healthy", "data": {"surprise": 1}}]}, 422),
        ({"fixtures": [{"base": "healthy", "data": {}}] * 2}, 422),
    ],
)
async def test_a_bad_fixture_load_changes_nothing(
    client: httpx.AsyncClient, body: dict[str, object], status: int
) -> None:
    assert (await client.post("/_control/scenario", json=body)).status_code == status
    assert (await client.get("/_control/scenario")).json()["loaded"] == FIXTURES


async def test_faults_are_used_up(client: httpx.AsyncClient) -> None:
    rule = {"operation": "instances.get_health", "kind": "error", "times": 1}
    await client.post("/_control/faults", json={"faults": [rule]})
    assert (await client.get(HEALTH)).status_code == 503
    assert (await client.get(HEALTH)).status_code == 200


async def test_a_lost_reply_still_took_effect(client: httpx.AsyncClient) -> None:
    rule = {"operation": "instances.restart", "kind": "lost_reply"}
    await client.post("/_control/faults", json={"faults": [rule]})
    reply = await client.post(RESTART, json={"reason": "r"}, headers={"Idempotency-Key": "k9"})
    assert reply.status_code == 504
    path = "/v1/accounts/AK-1006/operations/by-key"
    found = await client.get(path, params={"idempotency_key": "k9"})
    assert found.json()["data"]["operation_id"] == "op-000001"


async def test_an_account_answers_only_its_own_customer(client: httpx.AsyncClient) -> None:
    other = await client.get(HEALTH, headers={"X-Customer-Contact": "5550100001"})
    nobody = await client.get(HEALTH, headers={"X-Customer-Contact": ""})
    by_email = await client.get(
        "/v1/accounts/AK-1001/instances", headers={"X-Customer-Contact": "asha.verma%40example.com"}
    )
    assert (other.status_code, other.json()["error"]["code"]) == (404, "NOT_FOUND")
    assert (nobody.status_code, nobody.json()["error"]["code"]) == (401, "UNAUTHORIZED")
    assert by_email.status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({"Host": "evil.example:8089"}, id="rebound-host"),
        pytest.param({"Origin": "https://evil.example"}, id="foreign-origin"),
        pytest.param({"Sec-Fetch-Site": "cross-site"}, id="cross-site"),
    ],
)
async def test_a_page_of_another_site_can_neither_read_nor_change_the_mock(
    client: httpx.AsyncClient, headers: dict[str, str]
) -> None:
    read = await client.get("/_control/customers", headers=headers)
    write = await client.post("/_control/scenario", json={"ids": ["healthy"]}, headers=headers)
    assert (read.status_code, write.status_code) == (403, 403)


async def test_the_compose_service_name_and_a_configured_page_may_call_the_mock() -> None:
    page = "http://127.0.0.1:8088"
    app = create_app(MockSettings(_env_file=None, cors_origins=[page]))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://mock-gpucloud:8081"
    ) as client:
        engine = await client.get("/_control/customers")
        browser = await client.get(
            "/_control/customers",
            headers={"Host": "127.0.0.1:8089", "Origin": page, "Sec-Fetch-Site": "same-site"},
        )
    assert (engine.status_code, browser.status_code) == (200, 200)
    assert browser.headers["access-control-allow-origin"] == page
