"""What every linter rule receives: the compiled graph, the environment, and shared analyses."""

from dataclasses import dataclass, field
from functools import cached_property

from engine.domain.contact import ContactChannel
from engine.expr.port import ExpressionEngine
from engine.graph.analysis.algorithms import reachable, reverse
from engine.graph.analysis.dataflow import Dataflow, analyze_dataflow
from engine.graph.compiled import CompiledGraph
from engine.graph.diagnostics import DiagnosticFactory
from engine.graph.linter.expression_types import ExpressionTypes
from engine.graph.subgraphs import ResolvedGraphFacts, SubgraphResolver
from engine.graph.templates import DEFAULT_FILTERS, TemplateSyntax
from engine.graph.tools import TargetEnvironment, ToolCatalog
from engine.graph.types import LayeredTypeRegistry, TypeRegistry
from engine.graph.vocabulary import InMemoryVocabulary, Vocabulary

KNOWN_CHANNELS = frozenset(channel.value.lower() for channel in ContactChannel)
"""The engine's channels (`ContactChannel`): `web`, `whatsapp`, `cli`, …"""


@dataclass(frozen=True, slots=True, kw_only=True)
class ValidationEnv:
    """Everything validation needs from outside the graph file."""

    expressions: ExpressionEngine
    templates: TemplateSyntax
    types: TypeRegistry
    tools: ToolCatalog
    target: TargetEnvironment = TargetEnvironment.LOCAL
    template_filters: frozenset[str] = field(default=DEFAULT_FILTERS)
    channels: frozenset[str] = field(default=KNOWN_CHANNELS)
    """Channel names the conversation layer knows (lower case), for V027."""
    vocabulary: Vocabulary = field(default_factory=InMemoryVocabulary)
    """The shared names `accepts` and `offers` use, for V039."""


class LintContext:
    """Per-graph view shared by the rules; analyses are computed once, on first use."""

    def __init__(
        self, graph: CompiledGraph, env: ValidationEnv, subgraphs: SubgraphResolver
    ) -> None:
        self.graph = graph
        self.env = env
        self.subgraphs = subgraphs
        self.diagnostics = DiagnosticFactory(graph.source)
        self.facts = ResolvedGraphFacts(subgraphs, frozenset(graph.spec.context))
        self.types: TypeRegistry = LayeredTypeRegistry(graph.local_types, env.types)

    @cached_property
    def adjacency(self) -> dict[str, list[str]]:
        return {
            node_id: [t for t in node.successors() if t in self.graph.nodes]
            for node_id, node in self.graph.nodes.items()
        }

    @cached_property
    def starts(self) -> list[str]:
        candidates = [self.graph.entry, self.graph.on_prompt_expired, self.graph.on_human_request]
        return [n for n in candidates if n is not None and n in self.graph.nodes]

    @cached_property
    def reachable(self) -> set[str]:
        return reachable(self.adjacency, self.starts)

    @cached_property
    def reaches_sink(self) -> set[str]:
        return reachable(reverse(self.adjacency), self.graph.sinks())

    @cached_property
    def dataflow(self) -> Dataflow:
        return analyze_dataflow(self.graph, self.facts, self.reachable)

    @cached_property
    def expression_types(self) -> ExpressionTypes:
        return ExpressionTypes.of_spec(self.graph.spec, self.types)
