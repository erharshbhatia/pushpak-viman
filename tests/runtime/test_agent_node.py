"""An `AGENT` node inside the durable runtime, on memory and Postgres: real walker, tool
gateway, evidence rows, model audit and ADK runner; only Gemini's HTTP transport is scripted."""

import json
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, replace
from datetime import timedelta

import pytest
from pydantic import SecretStr

from engine.bootstrap import (
    ModelGateway,
    RuntimeBundle,
    build_runtime,
    build_tools,
    node_model_scope,
)
from engine.domain.correlation import Correlation
from engine.domain.model_call import ModelCall, ModelPurpose
from engine.domain.outcome import Completed, NeedInput
from engine.domain.tool_call import ToolCallRecord, ToolCallStatus
from engine.domain.traversal import TraversalId
from engine.domain.visit import NodeVisit
from engine.graph.spec.nodes.confirm import ConfirmSpec
from engine.nodes.registry import ExecutorRegistry
from engine.observability.tracing import SpanHandle, SpanKind, SpanSpec, Tracer
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.port import Started, StartRequest
from engine.settings import ModelSettings
from tests.graph_fixtures import load_registry
from tests.models.scripted_gemini import Json, ScriptedGemini, calls, submit
from tests.nodes.depot import HELD, PLANTED, DepotConnector, install_depot
from tests.runtime.conftest import HarnessFactory
from tests.runtime.crash import SimulatedCrash, crashing_registry
from tests.runtime.harness import FIXTURES, Harness

GRAPH = "depot_check@1"


class NoCorrelations:
    async def on_registered(self, uow: UnitOfWork, correlation: Correlation) -> None:
        raise AssertionError("an agent only reads: nothing registers a correlation")


@dataclass
class AgentRig:
    """A worker whose runtime has the tool and model gateways wired, as a process does."""

    harness: Harness
    bundle: RuntimeBundle

    async def start(self, graph: str = GRAPH) -> Started:
        case_id = await self.harness.open_case()
        started = await self.bundle.runtime.start_traversal(
            StartRequest(graph=graph, case_id=case_id)
        )
        assert isinstance(started, Started), started
        return started

    async def visit(self, tid: TraversalId) -> NodeVisit:
        (visit,) = [v for v in await self.harness.visits(tid) if v.node_id == "investigate"]
        return visit

    async def tool_calls(self, tid: TraversalId) -> list[ToolCallRecord]:
        async with self.harness.container.uow_factory() as uow:
            return list((await uow.tool_calls.list_for_traversal(tid, limit=100)).items)

    async def model_calls(self, tid: TraversalId) -> list[ModelCall]:
        async with self.harness.container.uow_factory() as uow:
            return list((await uow.model_calls.list_for_traversal(tid, limit=100)).items)


@asynccontextmanager
async def agent_rig(
    make_harness: HarnessFactory,
    depot: DepotConnector,
    *,
    owner: str = "worker-a",
    executors: ExecutorRegistry | None = None,
    tracer: Tracer | None = None,
    api_key: str | None = "test-key",
) -> AsyncIterator[AgentRig]:
    async with make_harness(owner=owner) as harness:
        models = ModelGateway(
            ModelSettings(google_api_key=None if api_key is None else SecretStr(api_key)),
            clock=harness.clock,
            recorder=harness.container.models.recorder,
            tracer=tracer,
        )
        container = replace(
            harness.container, models=models, tracer=tracer or harness.container.tracer
        )
        bundle = build_runtime(
            container,
            load_registry(FIXTURES / "agent", extension_hooks=[install_depot]),
            executors=executors,
            tool_scope=build_tools(
                container, connectors=[depot], correlation_listener=NoCorrelations()
            ).scope,
            model_scope=node_model_scope(container),
            owner=owner,
        )
        try:
            yield AgentRig(harness, bundle)
        finally:
            await models.aclose()


def cite_everything(gemini: ScriptedGemini) -> Json:
    evidence = [{"tool_call_id": ref, "shows": "it is stuck"} for ref in gemini.evidence_refs()]
    return submit({"cause": "a torn label", "evidence": evidence})


def investigation() -> ScriptedGemini:
    return ScriptedGemini(
        calls(("depot_get_item", {"item_id": "i-1"}), ("depot_events", {"item_id": "i-1"})),
        cite_everything,
    )


async def test_an_investigation_is_saved_and_audited(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini, depot = investigation(), DepotConnector()
    gemini.install(monkeypatch)
    async with agent_rig(make_harness, depot) as rig:
        started = await rig.start()
        tid = started.traversal_id
        visit = await rig.visit(tid)
        rows = await rig.tool_calls(tid)
        (model_call,) = await rig.model_calls(tid)

    assert isinstance(started.outcome, NeedInput)
    assert started.outcome.prompt.text == "Cause: a torn label. Does that help?"
    assert visit.edge_label == "next"
    # What the model cited are the stored evidence rows of this very visit.
    recorded = {str(row.tool_call_id) for row in rows}
    assert {row.operation for row in rows} == {"depot.get_item", "depot.events"}
    assert {(row.node_id, row.visit_seq, row.status) for row in rows} == {
        ("investigate", visit.visit_seq, ToolCallStatus.CONFIRMED)
    }
    output = visit.result["output"]
    assert isinstance(output, dict)
    cited = output["evidence"]
    assert isinstance(cited, list)
    assert {str(item["tool_call_id"]) for item in cited if isinstance(item, dict)} == recorded
    assert (model_call.purpose, model_call.visit_seq, model_call.prompt_ref) == (
        ModelPurpose.AGENT,
        visit.visit_seq,
        "depot_check@1:why_stuck",
    )
    # The model never saw what the connector marks as personal data.
    assert "+445550000001" not in str(gemini.requests)


class SpanLog:
    """A tracer that keeps what each span was opened with and updated to."""

    def __init__(self) -> None:
        self.spans: list[tuple[SpanSpec, dict[str, object]]] = []

    @contextmanager
    def span(self, spec: SpanSpec) -> Iterator[SpanHandle]:
        seen: dict[str, object] = {}
        self.spans.append((spec, seen))

        class Handle:
            def update(self, *, metadata: Mapping[str, object] | None = None, **_: object) -> None:
                seen.update(metadata or {})

        yield Handle()

    async def aclose(self) -> None:
        return None


async def test_a_run_and_each_of_its_tool_calls_are_traced_once(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    investigation().install(monkeypatch)
    log = SpanLog()
    async with agent_rig(make_harness, DepotConnector(), tracer=log) as rig:
        tid = (await rig.start()).traversal_id
        rows = await rig.tool_calls(tid)

    assert [s.name for s, _ in log.spans if s.kind is SpanKind.GENERATION] == ["AGENT:agent"]
    tools = [seen for spec, seen in log.spans if spec.kind is SpanKind.TOOL]
    assert sorted(str(seen["tool_call_id"]) for seen in tools) == sorted(
        str(row.tool_call_id) for row in rows
    )


async def test_a_resumed_traversal_does_not_run_the_agent_again(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini, depot = investigation(), DepotConnector()
    gemini.install(monkeypatch)
    # The first worker dies in the node right after the agent's visit was committed.
    async with agent_rig(make_harness, depot, executors=crashing_registry(ConfirmSpec)) as first:
        case_id = await first.harness.open_case()
        with pytest.raises(SimulatedCrash):
            await first.bundle.runtime.start_traversal(StartRequest(graph=GRAPH, case_id=case_id))
        tid = TraversalId((await first.harness.traversal_of(case_id, "depot_check")).id)
        committed = await first.visit(tid)

    async with agent_rig(make_harness, depot, owner="worker-b") as second:
        second.harness.clock.advance(timedelta(seconds=31))
        report = await second.bundle.sweepers.run_once()
        done = await second.bundle.runtime.deliver_turn(tid, second.harness.turn(button="yes"))
        kept = await second.visit(tid)
        model_calls = await second.model_calls(tid)

    assert report.recovered == 1
    assert isinstance(done, Completed)
    assert done.outcome == "RESOLVED"
    assert kept == committed
    assert (len(gemini.requests), len(depot.calls), len(model_calls)) == (2, 2, 1)


async def test_a_run_that_dies_midway_starts_over_and_completes_once(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    depot = DepotConnector()

    def crash() -> None:
        raise SimulatedCrash("killed inside a tool call")

    depot.on_call = crash
    ScriptedGemini(calls(("depot_get_item", {"item_id": "i-1"}))).install(monkeypatch)
    async with agent_rig(make_harness, depot) as first:
        case_id = await first.harness.open_case()
        with pytest.raises(BaseException) as died:  # noqa: PT011 - ADK may group a kill
            await first.bundle.runtime.start_traversal(StartRequest(graph=GRAPH, case_id=case_id))
        assert "killed inside a tool call" in repr(died.value)
        tid = TraversalId((await first.harness.traversal_of(case_id, "depot_check")).id)

    depot.on_call = lambda: None
    investigation().install(monkeypatch)
    async with agent_rig(make_harness, depot, owner="worker-b") as second:
        second.harness.clock.advance(timedelta(seconds=31))
        await second.bundle.sweepers.run_once()
        visit = await second.visit(tid)

    assert visit.edge_label == "next"


async def test_invented_evidence_and_a_spent_token_budget_take_the_error_edge(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    invented = submit({"cause": "x", "evidence": [{"tool_call_id": "nope", "shows": "x"}]})
    look_up = calls(("depot_get_item", {"item_id": "i-1"}), tokens=1000)
    for script, failure in (
        (ScriptedGemini(invented, invented), "INVALID_EVIDENCE"),
        (ScriptedGemini(look_up), "BUDGET_EXCEEDED"),
    ):
        script.install(monkeypatch)
        async with agent_rig(make_harness, DepotConnector()) as rig:
            started = await rig.start()
            visit = await rig.visit(started.traversal_id)

        assert isinstance(started.outcome, Completed)
        assert started.outcome.outcome == "UNRESOLVED"
        assert visit.edge_label == "error"
        audit = visit.result["audit"]
        assert isinstance(audit, dict)
        assert audit["failure"] == failure
        assert script.unused_replies == 0


async def test_a_model_that_asks_for_someone_elses_data_gets_none(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """First on its own account, then because a tool result told it to."""
    foreign = calls(("depot_held", {"holder_id": "h-2"}))

    def cite_the_real_call(gemini: ScriptedGemini) -> Json:
        refs = [r["evidence_ref"] for r in gemini.tool_results() if r["ok"]]
        evidence = [{"tool_call_id": ref, "shows": "held"} for ref in refs]
        return submit({"cause": "held", "evidence": evidence})

    gemini = ScriptedGemini(foreign, calls(("depot_held", {})), foreign, cite_the_real_call)
    gemini.install(monkeypatch)
    depot = DepotConnector()
    async with agent_rig(make_harness, depot) as rig:
        tid = (await rig.start("held_check@1")).traversal_id
        visit = await rig.visit(tid)
        rows = await rig.tool_calls(tid)

    refused, answered, refused_again = gemini.tool_results()
    assert answered["result"][0]["what"] == PLANTED
    for reply in (refused, refused_again):
        assert reply["error"]["code"] == "INVALID_ARGUMENTS"
        assert "evidence_ref" not in reply
    assert depot.calls == [("depot.held", "h-1")]
    sent = json.dumps(gemini.requests)
    assert HELD["h-2"] not in sent
    assert '"h-1"' not in sent  # nor is the model told what was bound
    declared = [
        tool
        for group in gemini.requests[0]["tools"]
        for tool in group["functionDeclarations"]
        if tool["name"] == "depot_held"
    ]
    assert len(declared) == 1
    assert "holder_id" not in json.dumps(declared)
    assert visit.edge_label == "next"
    assert len(rows) == 1
    audit = visit.result["audit"]
    assert isinstance(audit, dict)
    tool_calls = audit["tool_calls"]
    assert isinstance(tool_calls, list)
    assert [c.get("error") for c in tool_calls if isinstance(c, dict)] == [
        "INVALID_ARGUMENTS",
        None,
        "INVALID_ARGUMENTS",
    ]


async def test_empty_evidence_gets_one_correction(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    nothing = submit({"cause": "a guess", "evidence": []})
    look_up = calls(("depot_get_item", {"item_id": "i-1"}))
    for script, label in (
        (ScriptedGemini(nothing, nothing), "error"),
        (ScriptedGemini(nothing, look_up, _cite_last), "next"),
    ):
        script.install(monkeypatch)
        async with agent_rig(make_harness, DepotConnector()) as rig:
            visit = await rig.visit((await rig.start()).traversal_id)

        assert visit.edge_label == label
        assert script.unused_replies == 0


def _cite_last(gemini: ScriptedGemini) -> Json:
    ref = gemini.tool_results()[-1]["evidence_ref"]
    return submit({"cause": "a torn label", "evidence": [{"tool_call_id": ref, "shows": "x"}]})


async def test_without_a_model_key_the_graph_takes_its_fallback(
    make_harness: HarnessFactory,
) -> None:
    async with agent_rig(make_harness, DepotConnector(), api_key=None) as rig:
        started = await rig.start()
        visit = await rig.visit(started.traversal_id)

    assert isinstance(started.outcome, Completed)
    assert started.outcome.outcome == "UNRESOLVED"
    audit = visit.result["audit"]
    assert isinstance(audit, dict)
    assert audit["failure"] == "MODEL_NOT_CONFIGURED"
