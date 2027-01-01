"""What a calling graph may know about the graphs it references (V012, `SUBGRAPH` writes)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from engine.graph.spec.graph import GraphSpec
from engine.graph.spec.manifest import GraphKind, InterfaceSpec


@dataclass(frozen=True, slots=True)
class SubgraphSummary:
    """A graph's interface, the outputs each outcome returns, and the graphs it calls."""

    ref: str
    kind: GraphKind
    interface: InterfaceSpec | None
    outputs_by_outcome: Mapping[str, frozenset[str]] = field(default_factory=dict)
    subgraph_refs: frozenset[str] = frozenset()

    @property
    def outcomes(self) -> frozenset[str]:
        return frozenset(self.interface.outcomes) if self.interface else frozenset()

    @classmethod
    def of(cls, spec: GraphSpec) -> "SubgraphSummary":
        outputs: dict[str, frozenset[str]] = {}
        refs: set[str] = set()
        for node in spec.nodes.values():
            completion = node.completion()
            if completion is not None:
                outcome, names = completion
                outputs[outcome] = outputs[outcome] & names if outcome in outputs else names
            subgraph = node.subgraph_ref()
            if subgraph is not None:
                refs.add(subgraph.ref)
        return cls(
            ref=spec.ref,
            kind=spec.graph.kind,
            interface=spec.interface,
            outputs_by_outcome=outputs,
            subgraph_refs=frozenset(refs),
        )


class SubgraphResolver(Protocol):
    def summary(self, ref: str) -> SubgraphSummary | None: ...


class MappingSubgraphResolver:
    def __init__(self, summaries: Mapping[str, SubgraphSummary] | None = None) -> None:
        self._summaries = dict(summaries or {})

    def add(self, summary: SubgraphSummary) -> None:
        self._summaries[summary.ref] = summary

    def summary(self, ref: str) -> SubgraphSummary | None:
        return self._summaries.get(ref)


@dataclass(frozen=True, slots=True)
class ResolvedGraphFacts:
    """`GraphFacts` for node hooks, backed by a `SubgraphResolver`."""

    resolver: SubgraphResolver
    declared_slots: frozenset[str]

    def subgraph_outcomes(self, ref: str) -> frozenset[str] | None:
        summary = self.resolver.summary(ref)
        return summary.outcomes if summary else None

    def subgraph_outputs(self, ref: str, outcome: str) -> frozenset[str] | None:
        summary = self.resolver.summary(ref)
        if summary is None:
            return None
        return summary.outputs_by_outcome.get(outcome, frozenset())
