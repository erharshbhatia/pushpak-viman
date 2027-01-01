"""Executor test support: compile a small graph from YAML text and build the `NodeContext`
of one of its nodes (the walker's context class over hand-made frames; no storage)."""

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID

from ruamel.yaml import YAML

from engine.domain.clock import FrozenClock
from engine.domain.facts import Fact, FactSource, Provenance
from engine.domain.ids import seeded_id_generator
from engine.domain.placement import PlacedAnswer
from engine.domain.signal import StoredSignal
from engine.domain.traversal import Frame, SubgraphReturn, TraversalId
from engine.domain.turn import Turn, TurnId
from engine.domain.values import JsonValue
from engine.expr.cel_adapter import CelExpressionEngine
from engine.expr.functions import builtin_functions
from engine.expr.unknown import Value
from engine.graph.compiled import CompiledGraph
from engine.graph.compiler import CompileEnv
from engine.graph.compiler import compile_graph as engine_compile
from engine.graph.jinja_syntax import JinjaTemplateSyntax
from engine.graph.positions import SourceMap
from engine.graph.spec.graph import GraphSpec, parse_graph_spec
from engine.nodes.extraction import DeterministicSlotExtractor
from engine.response.templates import SandboxTemplateRenderer
from engine.runtime.context import WalkerNodeContext
from engine.runtime.port import WakeTrigger
from engine.runtime.services import NodeServices, WakeContext

NOW = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
TRAVERSAL = TraversalId(UUID(int=1))
SERVICES = NodeServices(
    expressions=CelExpressionEngine(builtin_functions()),
    renderer=SandboxTemplateRenderer(),
    extractor=DeterministicSlotExtractor(),
)


def compile_graph(text: str) -> CompiledGraph:
    """Parse and compile (not validate): executor tests use partial graphs on purpose."""
    spec = parse_graph_spec(YAML(typ="safe").load(text), SourceMap.empty())
    assert isinstance(spec, GraphSpec), spec
    graph = engine_compile(spec, CompileEnv(SERVICES.expressions, JinjaTemplateSyntax()))
    assert not graph.issues, graph.issues
    return graph


def fact(value: Value, *, source: FactSource = FactSource.COMPUTED, at: datetime = NOW) -> Fact:
    return Fact(value, Provenance(source=source, observed_at=at))


def context(
    graph: CompiledGraph,
    node_id: str,
    *,
    ctx: Mapping[str, Fact] | None = None,
    inputs: Mapping[str, Fact] | None = None,
    attempts: Mapping[str, int] | None = None,
    answer: Turn | None = None,
    prompt_state: Mapping[str, JsonValue] | None = None,
    signal: StoredSignal | None = None,
    returned: SubgraphReturn | None = None,
    now: datetime = NOW,
    wake_started_at: datetime = NOW,
    services: NodeServices = SERVICES,
    turn_session_id: str | None = None,
    placed: Mapping[str, PlacedAnswer] | None = None,
    wake_turn: Turn | None = None,
    stack: Sequence[Frame] = (),
) -> WalkerNodeContext:
    frame = Frame(
        graph_id=graph.id,
        graph_version=graph.version,
        cursor=node_id,
        ctx=dict(ctx or {}),
        inputs=dict(inputs or {}),
        attempts=dict(attempts or {}),
        returned=returned,
    )
    return WalkerNodeContext(
        graph=graph,
        node=graph.node(node_id),
        traversal_id=TRAVERSAL,
        frame=frame,
        frame_depth=0,
        visit_seq=1,
        now=now,
        ids=seeded_id_generator(FrozenClock(now), seed=1),
        wake=WakeContext(
            trigger=WakeTrigger.TURN,
            started_at=wake_started_at,
            turn=answer if wake_turn is None else wake_turn,
            turn_session_id=turn_session_id,
            placed=dict(placed or {}),
        ),
        services=services,
        answer=answer,
        prompt_state=prompt_state,
        signal=signal,
        stack=stack,
    )


def turn(text: str | None = None, *, button: str | None = None) -> Turn:
    return Turn(id=TurnId(UUID(int=99)), text=text, button=button)


ROOT_HEADER = """
graph: {id: g, version: 1, kind: ROOT, title: Test}
intents:
  - {id: g, description: Test, examples: {en: ["test"]}}
defaults: {prompt_ttl: 24h, on_prompt_expired: end}
"""
