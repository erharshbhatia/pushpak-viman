"""The builder's end-to-end scenario through the builder API.

`graphs/` imported as `make seed-graphs` does → a draft from `renew_reservation@1` → a response
template changed → validate → check (one worker tick) → publish `renew_reservation@2` with
activation → a new traversal starts on @2 while one started before stays on @1 and completes
there → roll back to @1 → new traversals start on @1 → retire @2 (no longer active) → the
traversal pinned to @2 still resolves and completes on it.

Traversals run on the durable runtime of the same store, with the built-in connector only:
`identify_account`'s lookups fail (`error` edges), so every traversal asks for an ID,
hands off, and completes `NOT_IDENTIFIED` when the handoff SLA fires. That path needs no
model and no mock, and it visits both graph versions' frames, which is what the scenario
proves; the changed template itself is proven by the stored rows and the scenario check."""

import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx

from engine.application.builder.importing import plan_import
from engine.application.builder.ports import ScenarioChecker
from engine.bootstrap import (
    Container,
    RuntimeBundle,
    build_builder_services,
    build_check_runner,
    build_graph_importer,
    build_graph_loader,
    build_graph_validation_env,
    build_runtime,
    build_tools,
    keep_graphs_loaded,
)
from engine.domain.clock import FrozenClock
from engine.domain.traversal import TraversalId, TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.graph.compiled import GraphRef
from engine.graph.registry import GraphRegistry
from engine.runtime.graphs import spec_document
from engine.runtime.port import Started, StartRequest
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX, router_app
from tests.builder.conftest import open_case, until
from tests.conftest import DEMO_GRAPHS
from tests.reserve.extension import install

GRAPH = "renew_reservation"
OLD_TEXT = "Renewal approved."
NEW_TEXT = "Renewal approved. Thank you for staying with us."
AN_ID = "acct-1001"


@dataclass
class ExitWorld:
    client: httpx.AsyncClient
    container: Container
    registry: GraphRegistry
    runtime: RuntimeBundle
    checker: ScenarioChecker

    @property
    def clock(self) -> FrozenClock:
        clock = self.container.clock
        assert isinstance(clock, FrozenClock)
        return clock

    async def start(self) -> tuple[TraversalId, str]:
        """A new traversal of the active `renew_reservation`, as routing would start it."""
        active = self.registry.active(GRAPH)
        assert active is not None
        started = await self.runtime.runtime.start_traversal(
            StartRequest(graph=str(active), case_id=await open_case(self.container))
        )
        assert isinstance(started, Started), started
        view = await self.runtime.runtime.get(started.traversal_id)
        assert view is not None
        assert view.status is TraversalStatus.AWAITING_INPUT, view
        return started.traversal_id, view.graph

    async def finish(self, traversal_id: TraversalId) -> list[str]:
        """Answer the ID question, let the handoff SLA fire; the graphs of its frames."""
        await self.runtime.runtime.deliver_turn(
            traversal_id, Turn(id=TurnId(self.container.ids.new()), text=AN_ID)
        )
        self.clock.advance(timedelta(minutes=20))
        await self.runtime.sweepers.run_once()
        view = await self.runtime.runtime.get(traversal_id)
        assert view is not None
        assert (view.status, view.outcome) == (TraversalStatus.COMPLETED, "NOT_IDENTIFIED"), view
        return [view.graph, *(frame.graph for frame in view.frames)]

    async def api(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        response = await self.client.request(method, f"{PREFIX}{path}", **kwargs)
        assert response.is_success, response.text
        body: dict[str, Any] = response.json()
        return body


@asynccontextmanager
async def exit_world(container: Container, checker: ScenarioChecker) -> AsyncIterator[ExitWorld]:
    """`graphs/` stored and activated in `container`, the process's registry kept loaded
    (reloads on every graph-change notification), a runtime, and the builder API."""
    plan = plan_import(DEMO_GRAPHS, build_graph_validation_env(extension_hooks=[install]))
    imported = await build_graph_importer(container).apply(plan, actor="seed", activate=True)
    assert imported.ok, imported.outcomes
    registry = GraphRegistry()
    loader = build_graph_loader(container, registry, extension_hooks=[install])
    tools = build_tools(container, connectors=[])
    runtime = build_runtime(
        container,
        registry,
        tool_scope=tools.scope,
        extension_hooks=[install],
        graph_refresher=loader,
        owner="exit-test",
    )
    services = build_builder_services(
        container, registry, loader, checker=checker, extension_hooks=[install]
    )
    transport = httpx.ASGITransport(app=router_app(services))
    try:
        async with (
            keep_graphs_loaded(container, registry, loader=loader, require_special=True),
            httpx.AsyncClient(transport=transport, base_url=BASE, headers=CLIENT_HEADERS) as client,
        ):
            yield ExitWorld(
                client=client,
                container=container,
                registry=registry,
                runtime=runtime,
                checker=checker,
            )
    finally:
        await tools.aclose()


type ScenarioPick = Callable[[list[Any]], list[Any]]


async def run_exit_scenario(world: ExitWorld, *, scenarios: ScenarioPick) -> dict[str, Any]:
    """The whole scenario; returns the finished check run (its report, for the caller)."""
    # 1. a draft from renew_reservation@1, with a response template changed
    created = await world.api(
        "POST", "/drafts", json={"graph_id": GRAPH, "kind": "ROOT", "from_version": 1}
    )
    assert (created["revision"], created["base_version"]) == (1, 1)
    spec = _replaced(created["spec"], OLD_TEXT, NEW_TEXT)
    saved = await world.client.put(
        f"{PREFIX}/drafts/{GRAPH}",
        json={
            "spec": spec,
            "layout": {"identify": {"x": 0, "y": 0}},
            "scenarios": scenarios(created["scenarios"]),
        },
        headers={"If-Match": created_etag(created), "X-Actor": "author"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.headers["ETag"] == '"2"'

    # 2. validate as the version it would become
    report = await world.api("POST", f"/drafts/{GRAPH}/validate?env=local", json={})
    assert (report["valid"], report["candidate"]) == (True, f"{GRAPH}@2"), report

    # 3. request the check and run the worker duty once
    queued = await world.api(
        "POST", f"/drafts/{GRAPH}/checks", json={}, headers={"X-Actor": "author"}
    )
    runner = build_check_runner(world.container, world.checker, owner="exit-test")
    tick = await runner.run_once()
    assert tick.finished is not None, tick
    check = await world.api("GET", f"/checks/{queued['check_id']}")
    assert check["status"] == "PASSED", json.dumps(check["report"], indent=2)

    # 4. a traversal started before the publish is on @1
    before, graph = await world.start()
    assert graph == f"{GRAPH}@1"

    # 5. publish with activation; every process reloads on the notification
    published = await world.api(
        "POST",
        f"/drafts/{GRAPH}/publish",
        json={"revision": 2, "env": "local", "activate": True},
        headers={"X-Actor": "author"},
    )
    assert published["ref"] == f"{GRAPH}@2"
    assert (published["activated"], published["previous_active"]) == (True, 1)
    await until(lambda: world.registry.active(GRAPH) == GraphRef(GRAPH, 2))
    stored = await world.api("GET", f"/graphs/{GRAPH}/versions/2")
    assert NEW_TEXT in json.dumps(stored["spec"])
    assert stored["layout"] == {"identify": {"x": 0, "y": 0}}
    assert stored["published_by"] == "author"
    assert NEW_TEXT in json.dumps(spec_document(world.registry.require(f"{GRAPH}@2").spec))
    assert NEW_TEXT not in json.dumps(spec_document(world.registry.require(f"{GRAPH}@1").spec))

    # 6. a new traversal starts on @2; the one started before finishes on @1
    after, graph = await world.start()
    assert graph == f"{GRAPH}@2"
    assert (await world.finish(before))[:2] == [f"{GRAPH}@1", f"{GRAPH}@1"]

    # 7. roll back: new traversals start on @1 again
    rolled = await world.api("PUT", f"/graphs/{GRAPH}/active", json={"version": 1})
    assert (rolled["changed"], rolled["previous"]) == (True, 2)
    await until(lambda: world.registry.active(GRAPH) == GraphRef(GRAPH, 1))
    _, graph = await world.start()
    assert graph == f"{GRAPH}@1"

    # 8. @2 is no longer active, so it can be retired; the traversal pinned to it resolves
    usage = await world.api("GET", f"/graphs/{GRAPH}/versions/2/usage")
    assert (usage["is_active"], usage["open_traversals"]) == (False, 1)
    retired = await world.api("POST", f"/graphs/{GRAPH}/versions/2/retire", json={"confirm": True})
    assert retired == {"ref": f"{GRAPH}@2", "open_traversals": 1}
    assert GraphRef(GRAPH, 2) in world.registry  # retired versions stay loaded
    assert (await world.finish(after))[:2] == [f"{GRAPH}@2", f"{GRAPH}@2"]

    kinds = [e["kind"] for e in (await world.api("GET", f"/graphs/{GRAPH}/events"))["items"]]
    assert kinds[:4] == ["RETIRED", "ACTIVATED", "ACTIVATED", "PUBLISHED"]
    return check


def created_etag(draft: dict[str, Any]) -> str:
    return f'"{draft["revision"]}"'


def _replaced(spec: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    text = json.dumps(spec)
    assert text.count(old) == 1, "the template to change is not unique"
    changed: dict[str, Any] = json.loads(text.replace(old, new))
    return changed
