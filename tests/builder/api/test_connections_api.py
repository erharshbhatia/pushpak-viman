"""`/v1/builder/connections`: installed connectors, what they offer, who uses them,
the reachability probe, and no secret in any answer.

The GPU cloud connector reads its settings from the environment here, with a sentinel token, a
base URL whose path holds it too, and talks to the
in-process mock. Every response body, error paths included, is searched for the sentinel.
"""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, SecretStr
from starlette.applications import Starlette
from starlette.routing import Mount

from connectors_builtin.connector import BuiltinConnector
from connectors_gpucloud.connector import build_connector
from connectors_gpucloud.extension import install
from connectors_gpucloud.settings import GpuCloudSettings
from engine.application.builder import connections as connections_module
from engine.bootstrap import Container, build_builder_services, build_graph_loader
from engine.domain.clock import FrozenClock
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from engine.graph.tools import OpClass
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.sdk import (
    Connector,
    ConnectorDescription,
    HealthOutcome,
    OperationContext,
    OperationOutcome,
    RawResponse,
    health_check,
    operation,
)
from mock_gpucloud.app import create_app
from mock_gpucloud.config import MockSettings
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX, assert_problem, router_app
from tests.builder.conftest import import_dir, store_document, toy_document

SENTINEL = "s3cr3t-SENTINEL-7f1c"
BASE_URL = f"http://mock.test:8081/api/{SENTINEL}"


class Ping(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    item_id: str


class LeakyConnector(Connector):
    """A careless third-party connector: it reports a full URL with credentials and an odd
    environment, and its health check fails with the secret in its message."""

    package: ClassVar[str] = "leaky"
    raise_in_check: ClassVar[bool] = False

    def connection_description(self) -> ConnectorDescription:
        return ConnectorDescription(
            title="Leaky system",
            environment=f"prod {SENTINEL}",
            endpoint=f"https://admin:{SENTINEL}@leaky.example:8443/v1?token={SENTINEL}",
            credentials_configured=True,
        )

    @operation("leaky.lookup", op_class=OpClass.READ, request=Ping, response=None)
    async def lookup(self, request: Ping, context: OperationContext) -> OperationOutcome:
        raise AssertionError("the probe must never call an operation")

    @operation("leaky.change", op_class=OpClass.WRITE_IDEMPOTENT, request=Ping, response=None)
    async def change(self, request: Ping, context: OperationContext) -> OperationOutcome:
        raise AssertionError("the probe must never call an operation")

    @health_check("leaky.ping")
    async def ping(self) -> HealthOutcome:
        if self.raise_in_check:
            raise RuntimeError(f"connect to https://admin:{SENTINEL}@leaky.example failed")
        return ToolError(ToolErrorCategory.AUTH, message=f"bad token {SENTINEL}", evidence=SENTINEL)


class SlowConnector(Connector):
    package: ClassVar[str] = "slow"

    @health_check("slow.ping", timeout_s=30.0)
    async def ping(self) -> HealthOutcome:
        await asyncio.sleep(30)
        return None


class SilentConnector(Connector):
    """No health check: the probe is `not_supported` and calls nothing."""

    package: ClassVar[str] = "silent"

    @operation("silent.read", op_class=OpClass.READ, request=Ping, response=None)
    async def read(self, request: Ping, context: OperationContext) -> OperationOutcome:
        raise AssertionError("the probe must never call an operation")

    @operation("silent.write", op_class=OpClass.WRITE_IDEMPOTENT, request=Ping, response=None)
    async def write(self, request: Ping, context: OperationContext) -> OperationOutcome:
        return RawResponse(None)


class Api:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client
        self.bodies: list[str] = []

    async def get(self, path: str) -> httpx.Response:
        response = await self.client.get(f"{PREFIX}{path}")
        self.bodies.append(response.text)
        return response

    async def post(self, path: str, **kwargs: Any) -> httpx.Response:
        response = await self.client.post(f"{PREFIX}{path}", **kwargs)
        self.bodies.append(response.text)
        return response

    def assert_no_secret(self) -> None:
        assert self.bodies
        for body in self.bodies:
            assert SENTINEL not in body
            assert "probe-user" not in body
            assert "admin" not in body


def gpucloud_document() -> dict[str, Any]:
    """A toy root graph that lists the GPU cloud connector and reads one of its tools."""
    document = toy_document("toy_survey@1")
    graph, nodes_in = document["graph"], document["nodes"]
    assert isinstance(graph, dict)
    assert isinstance(nodes_in, dict)
    header = dict(graph)
    header.update(id="toy_lookup", connectors=["gpucloud"])
    nodes = dict(nodes_in)
    nodes["lookup"] = {
        "type": "FETCH",
        "calls": {"detail": {"tool": "instances.list", "input": {"account_id": "'AK-1001'"}}},
        "edges": {"next": document["entry"], "error": document["entry"]},
    }
    return {**document, "graph": header, "nodes": nodes, "entry": "lookup"}


@pytest.fixture
async def api(
    container: Container,
    toy_dir: Path,
    env: ValidationEnv,
    frozen_clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[Api]:
    monkeypatch.setenv("GPUCLOUD_API_TOKEN", SENTINEL)
    monkeypatch.setenv("GPUCLOUD_BASE_URL", BASE_URL)
    monkeypatch.setenv("GPUCLOUD_ENVIRONMENT", "uat")
    result = await import_dir(container, toy_dir, env, activate=True)
    assert result.ok, result.outcomes
    await store_document(container, gpucloud_document())
    mock = create_app(
        MockSettings(
            _env_file=None,
            engine_url="http://engine.test",
            public_url="http://mock.test",
            allowed_hosts=["mock.test"],
            api_token=SecretStr(SENTINEL),
        ),
        clock=frozen_clock,
    )
    gpucloud = build_connector(
        GpuCloudSettings(_env_file=None),
        transport=httpx.ASGITransport(app=Starlette(routes=[Mount(f"/api/{SENTINEL}", app=mock)])),
    )
    builtin = BuiltinConnector(container.uow_factory, clock=frozen_clock, tenant_id="default")
    registry = GraphRegistry()
    loader = build_graph_loader(container, registry, extension_hooks=[install])
    await loader.load()
    services = build_builder_services(
        container,
        registry,
        loader,
        checker=None,
        extension_hooks=[install],
        connectors=[builtin, gpucloud, LeakyConnector(), SlowConnector(), SilentConnector()],
    )
    transport = httpx.ASGITransport(app=router_app(services))
    async with httpx.AsyncClient(
        transport=transport, base_url=BASE, headers=CLIENT_HEADERS
    ) as client:
        yield Api(client)
    await gpucloud.aclose()


def by_id(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["id"]: c for c in body["connectors"]}


async def test_lists_each_connector_without_secrets(api: Api) -> None:
    response = await api.get("/connections")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["target"] == "local"
    assert body["extension_hooks"] == ["connectors_gpucloud.extension:install"]
    connectors = by_id(body)
    assert list(connectors) == ["engine", "gpucloud", "leaky", "silent", "slow"]

    gpucloud = connectors["gpucloud"]
    assert gpucloud["module"] == "connectors_gpucloud.connector.GpuCloudConnector"
    assert gpucloud["environment"] == "uat"
    assert gpucloud["endpoint"] == "http://mock.test:8081"
    assert gpucloud["credentials_configured"] is True
    assert gpucloud["health_check"] == "gpucloud.reachability"
    assert gpucloud["extension_hooks"] == ["connectors_gpucloud.extension:install"]
    operations = {op["name"]: op for op in gpucloud["operations"]}
    detail = operations["instances.list"]
    assert detail["op_class"] == "READ"
    account = next(field for field in detail["inputs"] if field["name"] == "account_id")
    assert (account["type"], account["required"]) == ("string", True)
    assert account["title"] == "Account ID"  # plain labels reach the Connections page too
    assert detail["output"] == "list<gpucloud.Instance>"
    assert detail["ready_here"] is True
    assert detail["error_codes"] == []
    assert operations["tickets.create"]["op_class"] != "READ"
    assert "gpucloud.Instance" in gpucloud["types"]
    assert all(name.startswith("gpucloud.") for name in gpucloud["types"])

    builtin = connectors["engine"]
    assert builtin["environment"] is None
    assert builtin["endpoint"] is None
    assert builtin["credentials_configured"] is None
    assert builtin["health_check"] is None
    assert {op["name"] for op in builtin["operations"]} >= {"engine.counter.get"}

    leaky = connectors["leaky"]
    assert leaky["endpoint"] == "https://leaky.example:8443"
    assert leaky["environment"] is None
    api.assert_no_secret()


async def test_the_reported_endpoint_is_the_origin_only() -> None:
    url = AnyHttpUrl(
        f"http://probe-user:{SENTINEL}@mock.test:8081/api/{SENTINEL}?key={SENTINEL}#{SENTINEL}"
    )
    connector = build_connector(GpuCloudSettings(_env_file=None, base_url=url))
    try:
        assert connector.connection_description().endpoint == "http://mock.test:8081"
    finally:
        await connector.aclose()


async def test_lists_the_versions_and_drafts_that_use_a_connector(api: Api) -> None:
    draft = await api.post(
        "/drafts", json={"graph_id": "toy_lookup", "kind": "ROOT", "from_version": 1}
    )
    assert draft.status_code == 201, draft.text
    connectors = by_id((await api.get("/connections")).json())
    gpucloud = connectors["gpucloud"]
    assert gpucloud["versions"] == [
        {
            "ref": "toy_lookup@1",
            "graph_id": "toy_lookup",
            "version": 1,
            "status": "PUBLISHED",
            "is_active": False,
            "declared": True,
            "nodes": ["lookup"],
        }
    ]
    assert gpucloud["drafts"] == [
        {"graph_id": "toy_lookup", "revision": 1, "declared": True, "nodes": ["lookup"]}
    ]
    assert connectors["leaky"]["versions"] == []
    api.assert_no_secret()


async def test_a_draft_that_does_not_parse_still_reports_its_valid_nodes(api: Api) -> None:
    created = await api.post(
        "/drafts", json={"graph_id": "toy_lookup", "kind": "ROOT", "from_version": 1}
    )
    spec = created.json()["spec"]
    spec["nodes"]["broken"] = {"type": "FETCH", "calls": "not a map"}
    spec["graph"]["connectors"] = []
    saved = await api.client.put(
        f"{PREFIX}/drafts/toy_lookup", json={"spec": spec}, headers={"If-Match": '"1"'}
    )
    assert saved.status_code == 200, saved.text
    gpucloud = by_id((await api.get("/connections")).json())["gpucloud"]
    assert gpucloud["drafts"] == [
        {"graph_id": "toy_lookup", "revision": 2, "declared": False, "nodes": ["lookup"]}
    ]


async def test_probe_reaches_the_mock(api: Api) -> None:
    response = await api.post("/connections/gpucloud/probe", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == "gpucloud"
    assert body["status"] == "reachable"
    assert body["reachable"] is True
    assert body["error_class"] is None
    assert body["check"] == "gpucloud.reachability"
    assert body["latency_ms"] == 0  # frozen clock
    api.assert_no_secret()


async def test_probe_without_a_health_check_is_not_supported(api: Api) -> None:
    for connector_id in ("silent", "engine"):
        body = (await api.post(f"/connections/{connector_id}/probe", json={})).json()
        assert body["status"] == "not_supported"
        assert body["reachable"] is None
        assert body["check"] is None
        assert body["latency_ms"] is None


async def test_probe_failures_report_a_class_never_the_message(api: Api) -> None:
    failed = (await api.post("/connections/leaky/probe", json={})).json()
    assert failed["status"] == "unreachable"
    assert failed["reachable"] is False
    assert failed["error_class"] == "AUTH"
    LeakyConnector.raise_in_check = True
    try:
        raised = await api.post("/connections/leaky/probe", json={})
    finally:
        LeakyConnector.raise_in_check = False
    assert raised.status_code == 200
    assert raised.json()["error_class"] == "ERROR"
    api.assert_no_secret()


async def test_probe_times_out(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connections_module, "PROBE_TIMEOUT_S", 0.05)
    body = (await api.post("/connections/slow/probe", json={})).json()
    assert body["status"] == "unreachable"
    assert body["error_class"] == "TIMEOUT"


async def test_probe_errors_are_problems_without_secrets(api: Api) -> None:
    assert_problem(await api.post("/connections/nope/probe", json={}), 404, "NOT_FOUND")
    assert_problem(await api.post("/connections/gpucloud/probe", json={"x": 1}), 422, "BAD_REQUEST")
    no_client = await api.client.post(
        f"{PREFIX}/connections/gpucloud/probe", json={}, headers={"X-Builder-Client": ""}
    )
    api.bodies.append(no_client.text)
    assert no_client.status_code == 403
    assert_problem(await api.get("/connections/gpucloud"), 404, "NOT_FOUND")
    api.assert_no_secret()


async def test_the_openapi_document_names_no_secret(api: Api) -> None:
    response = await api.client.get("/openapi.json")
    assert "/v1/builder/connections" in response.json()["paths"]
    assert SENTINEL not in response.text
