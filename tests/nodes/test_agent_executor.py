"""`AGENT` executor: what it asks for, which edge it takes, and what it leaves in the audit.

The model side is a stand-in that plays one run against the real toolset and gateway; the real
ADK runner is driven in `tests/models/test_agent_runs_scripted.py`.
"""

import json
import re
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import BaseModel
from structlog.testing import capture_logs

from engine.bootstrap import build_graph_validation_env, runnable_node_types
from engine.domain.clock import FrozenClock
from engine.domain.facts import Fact, FactSource
from engine.domain.ids import IdGenerator
from engine.graph.compiled import CompiledGraph
from engine.graph.diagnostics import Diagnostic
from engine.graph.positions import SourceMap
from engine.graph.registry import GraphRegistry
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.graph.spec.nodes.agent import AgentSpec
from engine.graph.tools import TargetEnvironment
from engine.models.port import (
    AgentBudget,
    AgentFailure,
    AgentResult,
    AgentSuccess,
    AgentToolCallRecord,
    ModelFailureKind,
    ModelNotConfigured,
    ModelResult,
    Usage,
)
from engine.models.toolset import AgentToolFailure, AgentToolset
from engine.nodes.agent import AgentExecutor
from engine.nodes.base import registered_executors
from engine.nodes.ports import NodeAgentRequest, NodeModelRequest
from engine.nodes.results import Fail, Follow, NodeResult
from engine.runtime.graphs import spec_document
from engine.tools.gateway import ToolGateway
from engine.tools.results import CallScope
from engine.tools.scoped import ScopedTools
from tests.nodes.depot import DepotConnector, install_depot
from tests.nodes.support import (
    ROOT_HEADER,
    SERVICES,
    TRAVERSAL,
    compile_graph,
    context,
    fact,
)

GRAPH = (
    ROOT_HEADER
    + """
types:
  EvidenceRef:
    fields: {tool_call_id: {type: string}, shows: {type: string}}
context:
  item:    {type: string, source: CUSTOMER, pii: true}
  weight:  {type: decimal, source: ENTERPRISE}
  finding: {type: "map<string, string>", source: MODEL}
entry: look
nodes:
  look: &look
    type: AGENT
    goal: why_stuck
    input: {item: ctx.item, weight: ctx.weight}
    tools: [depot.get_item, depot.events]
    max_iterations: 5
    token_budget: 9000
    output:
      cause:    {type: string}
      score:    {type: decimal, required: false}
      evidence: {type: "list<local.EvidenceRef>"}
    save_as: ctx.finding
    edges: {next: done, error: done}
  quick:     {<<: *look, timeout: 5s}
  bound:     {<<: *look, tools: [{tool: depot.held, bind: {holder_id: ctx.item}}, depot.events]}
  bound_more: {<<: *look, tools: [{tool: depot.held, bind: {holder_id: ctx.item, status: ctx.weight}}]}
  unbound:   {<<: *look, tools: [depot.held]}
  optional:
    <<: *look
    output:
      cause:    {type: string}
      evidence: {type: "list<local.EvidenceRef>", required: false}
  no_prompt: {<<: *look, goal: nowhere}
  writes:    {<<: *look, tools: [depot.scrap]}
  no_error:  {<<: *look, goal: nowhere, edges: {next: done}}
  bad_type:  {<<: *look, output: {cause: {type: depot.Item}}}
  done: {type: COMPLETE, outcome: DONE}
prompts:
  why_stuck: Find out why the item does not move.
"""
)

type Play = Callable[[NodeAgentRequest[Any], AgentToolset], Awaitable[AgentResult[Any]]]

CEILING = AgentBudget(max_tool_calls=8, max_model_calls=12, timeout_s=60.0)


@dataclass
class PlayedModels:
    """`NodeModels` whose agent run is a function of the request and the toolset."""

    play: Play
    agent_budget: AgentBudget = CEILING
    tiers: frozenset[str] = frozenset()
    requests: list[NodeAgentRequest[Any]] = field(default_factory=list)

    async def structured[T: BaseModel](self, request: NodeModelRequest[T]) -> ModelResult[T]:
        raise AssertionError("an AGENT node makes no structured call of its own")

    async def agent[T: BaseModel](
        self, request: NodeAgentRequest[T], tools: AgentToolset
    ) -> AgentResult[T]:
        self.requests.append(request)
        return cast(AgentResult[T], await self.play(request, tools))


@pytest.fixture(scope="module")
def graph() -> CompiledGraph:
    return compile_graph(GRAPH)


@dataclass
class Bench:
    """Visits one node of the graph with a played model run."""

    graph: CompiledGraph
    clock: FrozenClock
    ids: IdGenerator
    depot: DepotConnector = field(default_factory=DepotConnector)

    async def visit(
        self,
        models: PlayedModels | None,
        *,
        node: str = "look",
        ctx: Mapping[str, Fact] | None = None,
        wired: bool = True,
    ) -> NodeResult:
        spec = self.graph.node(node).spec
        tools = ScopedTools(
            ToolGateway([self.depot], clock=self.clock, target=TargetEnvironment.LOCAL),
            tools=frozenset(use.tool for use in spec.tool_uses()),
            scope=CallScope(traversal_id=TRAVERSAL, node_id=node, visit_seq=1),
            ids=self.ids,
        )
        services = replace(
            SERVICES,
            tool_scope=(lambda _: tools) if wired else None,
            model_scope=None if models is None else (lambda _: models),
        )
        visit = context(
            self.graph,
            node,
            ctx={"item": fact("i-1", source=FactSource.CUSTOMER)} if ctx is None else ctx,
            now=self.clock.now(),
            services=services,
        )
        return await AgentExecutor().execute(spec, visit)


@pytest.fixture
def bench(graph: CompiledGraph, frozen_clock: FrozenClock, seeded_ids: IdGenerator) -> Bench:
    return Bench(graph, frozen_clock, seeded_ids)


async def look_up(tools: AgentToolset, item_id: str = "i-1") -> AgentToolCallRecord:
    spec = tools.specs()[0]
    result = await tools.call(spec.name, spec.request_model(item_id=item_id))
    failed = isinstance(result, AgentToolFailure)
    return AgentToolCallRecord(
        seq=1,
        name=spec.name,
        ok=not failed,
        evidence_ref=result.evidence_ref,
        error_code=result.code if isinstance(result, AgentToolFailure) else None,
    )


def success(
    request: NodeAgentRequest[Any], data: Mapping[str, object], *calls: AgentToolCallRecord
) -> AgentSuccess[Any]:
    return AgentSuccess(
        value=request.output_schema.model_validate(data),
        tool_calls=calls,
        usage=Usage(input_tokens=70, output_tokens=20, thinking_tokens=10),
        model_id="m",
        model_calls=2,
    )


async def cites_its_call(request: NodeAgentRequest[Any], tools: AgentToolset) -> AgentResult[Any]:
    call = await look_up(tools)
    evidence = [{"tool_call_id": call.evidence_ref, "shows": "it is stuck"}]
    data = {"cause": "label", "score": 0.5, "evidence": evidence}
    assert request.check is not None
    assert request.check(request.output_schema.model_validate(data)) is None
    return success(request, data, call)


def followed(result: NodeResult, label: str) -> Follow:
    assert isinstance(result, Follow), result
    assert result.label == label, result.audit
    return result


def test_agent_is_registered_and_the_builder_catalog_lists_it_as_runnable() -> None:
    assert isinstance(registered_executors()[AgentSpec], AgentExecutor)
    assert "AGENT" in runnable_node_types()


async def test_a_supported_finding_is_saved_with_model_provenance(bench: Bench) -> None:
    result = followed(await bench.visit(PlayedModels(cites_its_call)), "next")

    saved = result.writes["ctx.finding"]
    assert saved is not None
    assert saved.provenance.source is FactSource.MODEL
    assert saved.provenance.observed_at == bench.clock.now()
    assert result.output == saved.value
    assert isinstance(saved.value, dict)
    assert (saved.value["cause"], saved.value["score"]) == ("label", Decimal("0.5"))
    (call,) = cast(list[dict[str, object]], result.audit["tool_calls"])
    assert (call["tool"], call["ok"]) == ("depot.get_item", True)
    evidence = cast(list[dict[str, object]], saved.value["evidence"])
    assert evidence[0]["tool_call_id"] == call["tool_call_id"]
    assert (result.audit["model_id"], result.audit["tokens"]) == ("m", 100)


async def test_the_run_gets_the_goal_the_input_and_the_nodes_budget(bench: Bench) -> None:
    models = PlayedModels(cites_its_call)

    result = followed(await bench.visit(models), "next")

    (request,) = models.requests
    assert request.goal == "Find out why the item does not move."
    assert request.prompt_ref == "g@1:why_stuck"
    assert json.loads(request.input) == {"input": {"item": "[REDACTED]"}, "unknown": ["weight"]}
    assert request.budget == AgentBudget(
        max_tool_calls=8, max_model_calls=5, timeout_s=60.0, max_tokens=9000
    )
    # The slot is personal: the model never gets its value, and the audit only names it.
    assert result.audit["inputs"] == ["item"]
    assert result.audit["unknown_inputs"] == ["weight"]
    assert "i-1" not in json.dumps(result.audit)


async def test_the_node_timeout_shortens_the_run_and_settings_cap_it(bench: Bench) -> None:
    models = PlayedModels(
        cites_its_call, agent_budget=AgentBudget(max_tool_calls=1, max_model_calls=2, timeout_s=9)
    )

    await bench.visit(models, node="quick")
    await bench.visit(models, node="look")

    assert [r.budget.timeout_s for r in models.requests] == [5.0, 9.0]
    assert {r.budget.max_model_calls for r in models.requests} == {2}


async def test_invented_evidence_is_reported_for_correction_and_then_refused(
    bench: Bench,
) -> None:
    told: list[str | None] = []

    async def invents(request: NodeAgentRequest[Any], tools: AgentToolset) -> AgentResult[Any]:
        call = await look_up(tools)
        evidence = [
            {"tool_call_id": call.evidence_ref, "shows": "real"},
            {"tool_call_id": "made-up-5550123456", "shows": "invented"},
        ]
        data = {"cause": "label", "evidence": evidence}
        assert request.check is not None
        told.append(request.check(request.output_schema.model_validate(data)))
        return success(request, data, call)

    result = followed(await bench.visit(PlayedModels(invents)), "error")

    assert told[0] is not None
    assert told[0].startswith("evidence[1].tool_call_id: not the evidence_ref")
    assert result.audit["failure"] == "INVALID_EVIDENCE"
    assert result.audit["reason"] == told[0]
    assert "5550123456" not in json.dumps(result.audit)
    assert result.writes == {}


async def test_a_failed_look_up_supports_no_finding(bench: Bench) -> None:
    async def finds_nothing(
        request: NodeAgentRequest[Any], tools: AgentToolset
    ) -> AgentResult[Any]:
        call = await look_up(tools, "gone")
        evidence = [{"tool_call_id": call.evidence_ref, "shows": "no such item"}]
        return success(request, {"cause": "unknown item", "evidence": evidence}, call)

    result = followed(await bench.visit(PlayedModels(finds_nothing)), "error")

    (call,) = cast(list[dict[str, object]], result.audit["tool_calls"])
    assert (call["ok"], call["error"]) == (False, "NOT_FOUND")
    assert result.audit["failure"] == "INVALID_EVIDENCE"


@pytest.mark.parametrize("kind", list(ModelFailureKind))
async def test_every_typed_failure_takes_the_error_edge(
    bench: Bench, kind: ModelFailureKind
) -> None:
    async def fails(request: NodeAgentRequest[Any], tools: AgentToolset) -> AgentResult[Any]:
        refused = AgentToolCallRecord(
            seq=1, name="wipe_disk", ok=False, error_code="TOOL_NOT_ALLOWED"
        )
        return AgentFailure(kind=kind, detail="why", tool_calls=(refused,))

    result = followed(await bench.visit(PlayedModels(fails)), "error")

    assert result.audit["failure"] == kind.value
    assert result.audit["reason"] == f"agent run failed: {kind.value}: why"
    assert result.audit["tool_calls"] == [
        {"tool": "(not a declared tool)", "ok": False, "error": "TOOL_NOT_ALLOWED"}
    ]
    assert result.writes == {}


@pytest.mark.parametrize(
    ("node", "reason"),
    [
        ("no_prompt", "the graph has no prompt 'nowhere'"),
        ("writes", "tool 'depot.scrap' is WRITE_IDEMPOTENT, not READ"),
        ("bad_type", "type depot.Item is not a type of this graph"),
        ("unbound", "tool 'depot.held' needs holder_id bound by the workflow"),
        ("bound_more", "no value for the bound depot.held.status"),
    ],
)
async def test_a_run_that_cannot_be_set_up_calls_no_model(
    bench: Bench, node: str, reason: str
) -> None:
    models = PlayedModels(cites_its_call)

    result = followed(await bench.visit(models, node=node), "error")

    assert result.audit == {"reason": reason}
    assert models.requests == []
    assert bench.depot.calls == []


async def test_missing_gateways_take_the_error_edge(bench: Bench) -> None:
    no_models = followed(await bench.visit(None), "error")
    no_tools = followed(await bench.visit(PlayedModels(cites_its_call), wired=False), "error")

    assert no_models.audit == {"reason": "no model gateway is wired"}
    assert no_tools.audit == {"reason": "no tool gateway for agents is wired"}


async def test_a_draft_without_an_error_edge_fails_with_the_reason(bench: Bench) -> None:
    result = await bench.visit(PlayedModels(cites_its_call), node="no_error")

    assert result == Fail("AGENT 'no_error': the graph has no prompt 'nowhere'")


async def test_an_evidence_type_without_an_id_is_refused(
    frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    graph = compile_graph(GRAPH.replace("tool_call_id: {type: string}", "call: {type: string}"))

    result = await Bench(graph, frozen_clock, seeded_ids).visit(PlayedModels(cites_its_call))

    assert followed(result, "error").audit == {
        "reason": "type local.EvidenceRef needs a required string field 'tool_call_id'"
    }


# --- bound arguments, missing key, missing evidence ----------------------------------------


@pytest.mark.parametrize("value", [None, fact(None, source=FactSource.CUSTOMER)])
async def test_a_binding_without_a_value_calls_no_model(bench: Bench, value: Fact | None) -> None:
    models = PlayedModels(cites_its_call)
    ctx = {} if value is None else {"item": value}

    result = followed(await bench.visit(models, node="bound", ctx=ctx), "error")

    assert result.audit == {"reason": "no value for the bound depot.held.holder_id"}
    assert models.requests == []
    assert bench.depot.calls == []


async def test_bindings_are_evaluated_and_audited_by_name_only(bench: Bench) -> None:
    async def lists(request: NodeAgentRequest[Any], tools: AgentToolset) -> AgentResult[Any]:
        spec = tools.specs()[0]
        reply = await tools.call(spec.name, spec.request_model())
        evidence = [{"tool_call_id": reply.evidence_ref, "shows": "held"}]
        return success(request, {"cause": "held", "evidence": evidence})

    ctx = {"item": fact("h-1", source=FactSource.CUSTOMER)}
    result = followed(await bench.visit(PlayedModels(lists), node="bound", ctx=ctx), "next")

    assert bench.depot.calls == [("depot.held", "h-1")]
    assert result.audit["bound"] == {"depot.held": ["holder_id"]}
    assert "h-1" not in json.dumps(result.audit)


async def test_a_missing_model_key_takes_the_error_edge_and_is_logged(bench: Bench) -> None:
    async def no_key(request: NodeAgentRequest[Any], tools: AgentToolset) -> AgentResult[Any]:
        raise ModelNotConfigured("the key is not set")

    with capture_logs() as logs:
        result = followed(await bench.visit(PlayedModels(no_key)), "error")

    assert result.audit["failure"] == "MODEL_NOT_CONFIGURED"
    assert result.audit["reason"] == "no model is configured: the key is not set"
    assert [(e["event"], e["log_level"], e["node"]) for e in logs] == [
        ("agent.model_not_configured", "error", "look")
    ]


async def test_empty_evidence_is_refused_only_where_it_is_required(bench: Bench) -> None:
    told: list[str | None] = []

    async def cites_nothing(
        request: NodeAgentRequest[Any], tools: AgentToolset
    ) -> AgentResult[Any]:
        data: dict[str, object] = {"cause": "a guess", "evidence": []}
        assert request.check is not None
        told.append(request.check(request.output_schema.model_validate(data)))
        return success(request, data)

    required = followed(await bench.visit(PlayedModels(cites_nothing)), "error")
    followed(await bench.visit(PlayedModels(cites_nothing), node="optional"), "next")

    assert told[0] is not None
    assert told[0].startswith("evidence: empty.")
    assert told[1] is None
    assert (required.audit["failure"], required.audit["reason"]) == ("INVALID_EVIDENCE", told[0])
    assert required.writes == {}


# --- the spec's `input` -------------------------------------------------------------------


def _parsed(node: Mapping[str, object]) -> GraphSpec | list[Diagnostic]:
    base = {
        "type": "AGENT",
        "goal": "g",
        "tools": ["depot.get_item"],
        "max_iterations": 2,
        "token_budget": 100,
        "output": {"cause": {"type": "string"}},
        "save_as": "ctx.finding",
        "edges": {"next": "done", "error": "done"},
    }
    return parse_graph_spec(
        {
            "graph": {"id": "g", "version": 1, "kind": "ROOT", "title": "G"},
            "entry": "look",
            "nodes": {"look": {**base, **node}, "done": {"type": "COMPLETE", "outcome": "DONE"}},
        },
        SourceMap.empty(),
    )


def test_a_graph_without_input_is_valid_and_stored_as_before() -> None:
    parsed = _parsed({})

    assert isinstance(parsed, GraphSpec)
    nodes = cast(dict[str, dict[str, object]], spec_document(parsed)["nodes"])
    assert "input" not in nodes["look"]


def test_a_plain_tool_entry_is_stored_as_before_and_a_bound_one_round_trips() -> None:
    entry = {"tool": "depot.held", "bind": {"holder_id": "ctx.item"}}
    parsed = _parsed({"tools": ["depot.get_item", entry]})

    assert isinstance(parsed, GraphSpec)
    nodes = cast(dict[str, dict[str, object]], spec_document(parsed)["nodes"])
    assert nodes["look"]["tools"] == ["depot.get_item", entry]


@pytest.mark.parametrize(
    ("tools", "path"),
    [
        (["depot.held", {"tool": "depot.held", "bind": {"holder_id": "'h'"}}], "tools"),
        ([{"tool": "depot.held", "bind": {}}], "tools[0].bind"),
    ],
)
def test_a_repeated_tool_or_an_empty_bind_is_rejected(tools: list[object], path: str) -> None:
    parsed = _parsed({"tools": tools})

    assert isinstance(parsed, list)
    assert ("V001", f"nodes.look.{path}") in [(d.code, d.yaml_path) for d in parsed]


def test_an_input_name_the_model_could_misread_is_rejected() -> None:
    parsed = _parsed({"input": {"Item Id": "ctx.item"}})

    assert isinstance(parsed, list)
    assert [(d.code, d.yaml_path) for d in parsed] == [("V001", "nodes.look.input")]


def _findings(tmp_path: Path, node: str) -> set[tuple[str, str]]:
    graph = (
        ROOT_HEADER.replace("title: Test", "title: Test, connectors: [depot]")
        + f"""
context:
  finding: {{type: "map<string, string>", source: MODEL}}
entry: look
nodes:
  look:
    type: AGENT
    goal: g
    max_iterations: 2
    token_budget: 100
    output: {{cause: {{type: string}}}}
    save_as: ctx.finding
    edges: {{next: end, error: end}}
    {node}
  end: {{type: COMPLETE, outcome: DONE}}
prompts: {{g: Find out.}}
"""
    )
    (tmp_path / "g").mkdir()
    (tmp_path / "g" / "graph.yaml").write_text(graph)
    env = build_graph_validation_env(extension_hooks=[install_depot])
    (report,) = GraphRegistry().load_dir(tmp_path, env)
    return {(d.code, d.yaml_path) for d in report.diagnostics if "nodes.look" in d.yaml_path}


@pytest.mark.parametrize(
    ("node", "finding"),
    [
        (
            "{input: {item: params.nope}, tools: [depot.get_item]}",
            ("V005", "nodes.look.input.item"),
        ),
        ("{tools: [depot.get_item, depot.scrap]}", ("V008", "nodes.look.tools[1]")),
        ("{timeout: 20s, tools: [depot.get_item]}", None),
    ],
)
def test_validation_checks_the_input_and_tools_and_accepts_a_timeout(
    tmp_path: Path, node: str, finding: tuple[str, str] | None
) -> None:
    fields = "\n    ".join(part.strip() for part in re.split(r", (?=tools:)", node[1:-1]))

    assert _findings(tmp_path, fields) == ({finding} if finding else set())
