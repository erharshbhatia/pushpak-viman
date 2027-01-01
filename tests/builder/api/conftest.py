"""Builder API tests: the `/v1/builder` router over ASGI, wired by bootstrap's
`build_builder_services` on memory repositories, the test tenant's validation environment, the
toy graphs, and `ScriptedChecker` (a hand-written double of the engine's own
`ScenarioChecker` port; it stands in for the simulator, never for a model)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest

from engine.application.builder.checks import CheckRunner
from engine.application.builder.loader import GraphCatalogLoader
from engine.bootstrap import (
    Container,
    build_builder_services,
    build_check_runner,
    build_graph_loader,
)
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.builder import BuilderServices, create_builder_router
from engine.graph.linter.context import ValidationEnv
from engine.graph.registry import GraphRegistry
from tests.builder.checks.conftest import ScriptedChecker
from tests.builder.conftest import import_dir
from tests.reserve.extension import install

BASE = "http://127.0.0.1:8080"
PREFIX = "/v1/builder"
CLIENT_HEADERS = {"X-Builder-Client": "test"}
"""Every builder mutation needs it (local-only rule; reads do not care)."""
SCENARIOS: list[Any] = [{"id": "T1", "title": "takes the survey", "script": [{"user": "hi"}]}]


@dataclass
class BuilderApi:
    client: httpx.AsyncClient
    container: Container
    registry: GraphRegistry
    loader: GraphCatalogLoader
    services: BuilderServices
    checker: ScriptedChecker

    def runner(self) -> CheckRunner:
        return build_check_runner(self.container, self.checker, owner="api-test")

    async def draft(self, graph_id: str = "toy_survey", **body: Any) -> httpx.Response:
        payload = {"graph_id": graph_id, "kind": "ROOT", "from_version": 1, **body}
        return await self.client.post(f"{PREFIX}/drafts", json=payload)

    async def save(self, graph_id: str, revision: int | str | None, **body: Any) -> httpx.Response:
        current = (await self.client.get(f"{PREFIX}/drafts/{graph_id}")).json()
        payload = {
            "spec": current["spec"],
            "layout": current["layout"],
            "scenarios": current["scenarios"],
            **body,
        }
        headers = {} if revision is None else {"If-Match": f'"{revision}"'}
        return await self.client.put(f"{PREFIX}/drafts/{graph_id}", json=payload, headers=headers)

    async def passed_check(self, graph_id: str) -> dict[str, Any]:
        """Request a check of the draft and run it once through the worker duty."""
        queued = await self.client.post(f"{PREFIX}/drafts/{graph_id}/checks", json={})
        assert queued.status_code == 202, queued.text
        tick = await self.runner().run_once()
        assert tick.finished is not None
        return dict(queued.json())


def router_app(services: BuilderServices) -> Any:
    return create_api_app([create_builder_router(services)])


@pytest.fixture
async def api(
    container: Container, toy_dir: Path, env: ValidationEnv, reserve_tenant: None
) -> AsyncIterator[BuilderApi]:
    """`toy_survey@1` (active root) and `toy_rating@1` (subgraph) stored and loaded."""
    result = await import_dir(container, toy_dir, env, activate=True)
    assert result.ok, result.outcomes
    registry = GraphRegistry()
    loader = build_graph_loader(container, registry, extension_hooks=[install])
    await loader.load()
    checker = ScriptedChecker()
    services = build_builder_services(
        container, registry, loader, checker=checker, extension_hooks=[install]
    )
    transport = httpx.ASGITransport(app=router_app(services))
    async with httpx.AsyncClient(
        transport=transport, base_url=BASE, headers=CLIENT_HEADERS
    ) as client:
        yield BuilderApi(
            client=client,
            container=container,
            registry=registry,
            loader=loader,
            services=services,
            checker=checker,
        )


def assert_problem(response: httpx.Response, status: int, code: str) -> dict[str, Any]:
    """The problem-JSON shape with `status` and `code`."""
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body: dict[str, Any] = response.json()
    assert body["type"] == "about:blank"
    assert body["status"] == status
    assert body["title"]
    assert body["detail"]
    assert body["code"] == code
    for diagnostic in body.get("diagnostics", []):
        fields = {"code", "severity", "message", "yaml_path", "hint"}
        if diagnostic["code"] in {"FIXTURE_DATA", "FIXTURE_ID"}:
            fields.update(("field", "value", "fixture"))
        assert set(diagnostic) <= fields
        assert {"code", "severity", "message", "yaml_path"} <= set(diagnostic)
    return body
