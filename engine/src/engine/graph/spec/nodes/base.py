"""Base of every node spec, and the hooks the compiler and linter use instead of type switches.

Each node type is one module in this package with one spec class registered by
`@register_node_spec`. The class states its traits (sink, question, wait, …), its edge
labels (`edge_policy`), and — through small hook methods — which of its fields are
expressions, which `ctx` slots it writes on which edge label, and which responses, prompts,
tools, policies, or subgraphs it refers to. Linter rules call the hooks; they never switch on
the node type. Node executors import these classes.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Protocol

from pydantic import Field

from engine.graph.positions import YamlPath
from engine.graph.spec.common import CelSource, DurationOrExpr, duration_source
from engine.graph.spec.edges import EdgesMixin

TITLE_MAX = 120
COMMON_LABELS = frozenset({"error", "timeout", "unknown"})
SKIP = "skip"
TURN = "turn"


class ExprKind(StrEnum):
    VALUE = "VALUE"
    CONDITION = "CONDITION"
    """A guard, switch, or policy rule: may need an `unknown` edge (V010)."""


@dataclass(frozen=True, slots=True)
class ExprSite:
    """One expression field of a node, relative to the node (e.g. `("input", "id")`).

    `after_label` is set for expressions evaluated once the node has chosen an edge label
    (edge guards): they see that label's writes. `locals` are node-local names (`value`,
    `item`, `result`).
    """

    path: YamlPath
    source: CelSource
    kind: ExprKind = ExprKind.VALUE
    locals: frozenset[str] = frozenset()
    after_label: str | None = None


@dataclass(frozen=True, slots=True)
class RefSite:
    """A reference by id to a response or prompt (`per_item`: rendered once per option)."""

    path: YamlPath
    ref: str
    per_item: bool = False


class ToolAccess(StrEnum):
    READ = "READ"
    WRITE = "WRITE"


@dataclass(frozen=True, slots=True)
class ToolUse:
    path: YamlPath
    tool: str
    access: ToolAccess
    inputs: frozenset[str] | None = None
    """Input field names given (`None` when the node doesn't pass inputs, e.g. `AGENT`)."""


@dataclass(frozen=True, slots=True)
class EdgePolicy:
    """Edge labels a node type requires and allows (graph-format §6.3, V016)."""

    required: frozenset[str] = frozenset()
    optional: frozenset[str] = frozenset()
    optional_prefixes: tuple[str, ...] = ()
    any_label: bool = False
    hints: Mapping[str, str] = field(default_factory=dict)
    """Why a required label is required, for its V016 finding (e.g. the answers without an
    exit of their own on a `CHOOSE`)."""

    def allows(self, label: str) -> bool:
        return (
            (self.any_label and label != TURN)
            or label in self.required
            or label in self.optional
            or label.startswith(self.optional_prefixes)
        )


class GraphFacts(Protocol):
    """What node hooks may ask about the rest of the graph (subgraph interfaces)."""

    def subgraph_outcomes(self, ref: str) -> frozenset[str] | None: ...

    def subgraph_outputs(self, ref: str, outcome: str) -> frozenset[str] | None: ...

    @property
    def declared_slots(self) -> frozenset[str]: ...


def edge_policy(required: Iterable[str] = (), optional: Iterable[str] = ()) -> EdgePolicy:
    return EdgePolicy(required=frozenset(required), optional=frozenset(optional))


class NodeSpecBase(EdgesMixin):
    """Fields every node may have (graph-format §6.1)."""

    NODE_TYPE: ClassVar[str] = ""
    IS_SINK: ClassVar[bool] = False
    ASKS_QUESTION: ClassVar[bool] = False
    """Dialogue node that waits for an answer (`COLLECT`, `CONFIRM`, `CHOOSE`)."""
    IS_WAIT: ClassVar[bool] = False
    """Waits for an event, timer, or human: a bounded node for V015."""
    PAUSES: ClassVar[bool] = False
    """The traversal may pause here, so earlier facts may be stale afterwards (V010)."""
    IS_CONFIRMATION: ClassVar[bool] = False
    IS_WRITE: ClassVar[bool] = False
    """Changes something in an enterprise system (`ACT`)."""
    HANDS_OFF: ClassVar[bool] = False
    """Hands the case to a person (`HANDOFF`)."""
    COUNTS_AS_BOUND: ClassVar[bool] = False
    """Always a bounded node for V015 (e.g. `COLLECT` with `max_attempts`)."""
    BOUNDS_BY_GUARD: ClassVar[bool] = False
    """A bounded node when a guard compares a `ctx` counter and exits the cycle (`BRANCH`)."""
    USES_TIMEOUT: ClassVar[bool] = False
    """Its executor reads the common `timeout` (a tool-call deadline, or the wait's deadline);
    on any other node type the field has no effect (V022)."""

    type: str
    title: str | None = Field(default=None, min_length=1, max_length=TITLE_MAX)
    """The author's name for the node, for display only: no runtime effect."""
    description: str | None = None
    timeout: DurationOrExpr | None = None
    guard: CelSource | None = None

    # --- hooks (override in node types) ------------------------------------------------

    @classmethod
    def shape_problems(cls, raw: Mapping[str, object]) -> tuple[str, ...]:
        """Whole-node problems of raw node data, found without parsing it.

        Pydantic runs a model validator only once every field validates, so a node with a
        field error would hide its whole-node problems until a second validation. Parsing
        reports these alongside the field errors, so one validation lists everything
        (audit G-03). Types whose model validators check the raw shape override it.
        """
        return ()

    def own_expression_sites(self) -> Iterable[ExprSite]:
        return ()

    def writes(self, label: str, facts: GraphFacts) -> frozenset[str]:
        """`ctx` slots this node definitely writes when it leaves by `label`."""
        return frozenset()

    def write_targets(self) -> Iterable[tuple[YamlPath, str]]:
        """Every `ctx` path this node may write, with the field that names it (V006)."""
        save_as = getattr(self, "save_as", None)
        if isinstance(save_as, str) and save_as.startswith("ctx."):
            yield ("save_as",), save_as

    def type_refs(self) -> Iterable[tuple[YamlPath, str]]:
        """Every type this node names, with its field (V005)."""
        return ()

    def response_refs(self) -> Iterable[RefSite]:
        return ()

    def prompt_refs(self) -> Iterable[RefSite]:
        return ()

    def tool_uses(self) -> Iterable[ToolUse]:
        return ()

    def policy_ref(self) -> RefSite | None:
        return None

    def subgraph_ref(self) -> RefSite | None:
        return None

    def completion(self) -> tuple[str, frozenset[str]] | None:
        """For a sink that ends the graph with an outcome: (outcome, output names)."""
        return None

    def edge_policy(self, facts: GraphFacts) -> EdgePolicy:
        return EdgePolicy()

    # --- derived -----------------------------------------------------------------------

    def expression_sites(self) -> list[ExprSite]:
        sites: list[ExprSite] = []
        if self.guard is not None:
            sites.append(ExprSite(("guard",), self.guard, ExprKind.CONDITION))
        if self.timeout is not None:
            sites.append(ExprSite(("timeout",), duration_source(self.timeout)))
        sites.extend(self.own_expression_sites())
        for label, spec in self.edges.items():
            if isinstance(spec, str):
                continue
            for index, target in enumerate(spec):
                if target.when is not None:
                    sites.append(
                        ExprSite(
                            ("edges", label, index, "when"),
                            target.when,
                            ExprKind.CONDITION,
                            locals=frozenset({"result"}),
                            after_label=label,
                        )
                    )
        return sites

    def edge_targets(self) -> list[tuple[str, int | None, str]]:
        """(label, index in a guarded list or None, target node id) for every edge."""
        targets: list[tuple[str, int | None, str]] = []
        for label, spec in self.edges.items():
            if isinstance(spec, str):
                targets.append((label, None, spec))
            else:
                targets.extend((label, index, entry.to) for index, entry in enumerate(spec))
        return targets


class QuestionNodeSpec(NodeSpecBase):
    """A dialogue node that asks and waits (`prompt_ttl` overrides `defaults.prompt_ttl`)."""

    ASKS_QUESTION: ClassVar[bool] = True
    PAUSES: ClassVar[bool] = True

    prompt: str
    prompt_ttl: DurationOrExpr | None = None

    def response_refs(self) -> Iterable[RefSite]:
        return (RefSite(("prompt",), self.prompt),)

    def own_expression_sites(self) -> Iterable[ExprSite]:
        if self.prompt_ttl is None:
            return ()
        return (ExprSite(("prompt_ttl",), duration_source(self.prompt_ttl)),)
