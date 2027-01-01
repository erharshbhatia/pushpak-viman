"""`CompiledGraph`: a validated graph with expressions pre-compiled and edges normalized.

The walker never parses YAML shapes: every edge is `CompiledEdge(label, branches)`,
where each branch is `(guard, target)` and the last branch has no guard; every expression
field of a node is in `CompiledNode.exprs` under its YAML path relative to the node
(`"input.id"`, `"slot.validate"`, `"edges.next[0].when"`).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from engine.expr.port import CompiledExpr
from engine.graph.positions import SourceMap, YamlPath, format_yaml_path
from engine.graph.spec.common import GRAPH_REF
from engine.graph.spec.graph import GraphSpec
from engine.graph.spec.manifest import GraphKind
from engine.graph.spec.nodes.base import ExprSite, NodeSpecBase
from engine.graph.spec.policies import PolicySpec
from engine.graph.spec.responses import ResponseSpec
from engine.graph.templates import TemplateAnalysis
from engine.graph.types import TypeDef


@dataclass(frozen=True, slots=True, order=True)
class GraphRef:
    """`id@version`: how graphs are pinned and looked up (graph-format §11)."""

    id: str
    version: int

    def __str__(self) -> str:
        return f"{self.id}@{self.version}"

    @classmethod
    def parse(cls, text: str) -> "GraphRef | None":
        match = GRAPH_REF.match(text)
        return cls(match.group(1), int(match.group(2))) if match else None


@dataclass(frozen=True, slots=True)
class EdgeBranch:
    guard: CompiledExpr | None
    target: str


@dataclass(frozen=True, slots=True)
class CompiledEdge:
    """All targets of one edge label, in order; the first branch whose guard holds wins."""

    label: str
    branches: tuple[EdgeBranch, ...]

    @property
    def targets(self) -> tuple[str, ...]:
        return tuple(branch.target for branch in self.branches)


@dataclass(frozen=True, slots=True)
class CompiledSite:
    """An expression field of a node and its compiled form (`None` if it didn't compile)."""

    site: ExprSite
    expr: CompiledExpr | None


@dataclass(frozen=True, slots=True)
class CompiledNode:
    id: str
    spec: NodeSpecBase
    edges: Mapping[str, CompiledEdge]
    exprs: Mapping[str, CompiledExpr]
    sites: tuple[CompiledSite, ...] = ()

    @property
    def node_type(self) -> str:
        return self.spec.NODE_TYPE

    def expr(self, key: str) -> CompiledExpr:
        """The compiled expression at `key` (e.g. `"input.id"`); `KeyError` if absent."""
        return self.exprs[key]

    def successors(self) -> frozenset[str]:
        return frozenset(t for edge in self.edges.values() for t in edge.targets)


@dataclass(frozen=True, slots=True)
class CompiledRule:
    id: str
    when: CompiledExpr | None
    then: Mapping[str, CompiledExpr]


@dataclass(frozen=True, slots=True)
class CompiledPolicy:
    id: str
    spec: PolicySpec
    rules: tuple[CompiledRule, ...]
    on_unknown: Mapping[str, CompiledExpr] | None


@dataclass(frozen=True, slots=True)
class CompiledResponse:
    id: str
    spec: ResponseSpec
    templates: Mapping[tuple[str, str, str], TemplateAnalysis]
    """(section `text`|`fallback`, language, channel) → analysis of that template."""
    attachments: CompiledExpr | None = None


@dataclass(frozen=True, slots=True)
class CompileIssue:
    """Something the compiler could not compile; reported by the rule named in `code`."""

    code: str
    path: YamlPath
    message: str


@dataclass(frozen=True, slots=True)
class CompiledGraph:
    ref: GraphRef
    spec: GraphSpec
    nodes: Mapping[str, CompiledNode]
    policies: Mapping[str, CompiledPolicy] = field(default_factory=dict)
    responses: Mapping[str, CompiledResponse] = field(default_factory=dict)
    local_types: Mapping[str, TypeDef] = field(default_factory=dict)
    source: SourceMap = field(default_factory=SourceMap.empty)
    issues: tuple[CompileIssue, ...] = ()

    @property
    def id(self) -> str:
        return self.ref.id

    @property
    def version(self) -> int:
        return self.ref.version

    @property
    def kind(self) -> GraphKind:
        return self.spec.graph.kind

    @property
    def is_root(self) -> bool:
        return self.spec.is_root

    @property
    def entry(self) -> str:
        return self.spec.entry

    @property
    def on_prompt_expired(self) -> str | None:
        return self.spec.defaults.on_prompt_expired if self.spec.defaults else None

    @property
    def on_human_request(self) -> str | None:
        """Where a request for a person continues; None = not allowed."""
        return self.spec.defaults.on_human_request if self.spec.defaults else None

    def node(self, node_id: str) -> CompiledNode:
        return self.nodes[node_id]

    def sinks(self) -> frozenset[str]:
        return frozenset(n.id for n in self.nodes.values() if n.spec.IS_SINK)

    def subgraph_refs(self) -> frozenset[GraphRef]:
        refs: set[GraphRef] = set()
        for node in self.nodes.values():
            site = node.spec.subgraph_ref()
            parsed = GraphRef.parse(site.ref) if site else None
            if parsed is not None:
                refs.add(parsed)
        return frozenset(refs)


def site_key(path: YamlPath) -> str:
    return format_yaml_path(path)
