"""What the builder catalog returns (the builder's `/catalog/*`): plain values the router
serializes."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from engine.domain.inbox import EventKind
from engine.graph.tools import OpClass, Readiness, TargetEnvironment


@dataclass(frozen=True, slots=True, kw_only=True)
class NodeTypeInfo:
    """A node type as the palette shows it. Edge labels are those of a node with default
    config; labels a node's own config adds (a `BRANCH` switch's cases, `CHOOSE`
    `option.<id>` and, with fixed `choices`, `choice.<value>` per answer (`next` is
    then optional once every answer has its own exit), `WAIT_EVENT` `hint.<source>`, a
    `SUBGRAPH`'s outcomes) come from validating the graph (V016)."""

    type: str
    group: str
    traits: tuple[str, ...]
    required_edges: tuple[str, ...]
    optional_edges: tuple[str, ...]
    optional_edge_prefixes: tuple[str, ...]
    """Labels allowed by prefix, e.g. `business_error.` on `FETCH`."""
    any_label: bool
    """Any label is allowed until the config is known (a `SUBGRAPH` before its graph)."""
    common_edges: tuple[str, ...]
    """Labels every node may declare (`error`, `timeout`, `unknown`; `skip` with a guard)."""
    runnable: bool
    """An executor is registered, so traversals can visit it."""


@dataclass(frozen=True, slots=True, kw_only=True)
class FieldInfo:
    name: str
    type: str
    required: bool
    title: str | None = None
    """The plain label the builder shows instead of `name`; None: not declared."""
    description: str | None = None
    enum_labels: Mapping[str, str] = field(default_factory=dict)
    """A plain label per value, for an enum field (or a list of enum values)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CallbackInfo:
    """Status updates a write starts: an `ACT` of this tool links them by itself."""

    source: str
    """The event source the updates arrive on."""
    reference: str
    """The result field the updates carry."""
    title: str | None = None
    """The source's plain name (`title` in `event_sources.yaml`); None: not configured."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolInfo:
    name: str
    package: str
    op_class: OpClass
    inputs: tuple[FieldInfo, ...]
    output: str | None
    readiness: Mapping[TargetEnvironment, Readiness]
    business_errors: tuple[str, ...] = ()
    """Codes a `FETCH` may route on as `business_error.<CODE>`; empty: none declared."""
    title: str | None = None
    description: str | None = None
    group: str | None = None
    identity_inputs: tuple[str, ...] = ()
    business_error_labels: Mapping[str, str] = field(default_factory=dict)
    callbacks: tuple[CallbackInfo, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class NamedTypeInfo:
    name: str
    namespace: str
    fields: tuple[FieldInfo, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class FunctionInfo:
    name: str
    arity: int
    namespace: str | None
    may_return_unknown: bool
    doc: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SubgraphInfo:
    ref: str
    graph_id: str
    version: int
    title: str
    description: str | None
    inputs: tuple[FieldInfo, ...]
    outputs: tuple[FieldInfo, ...]
    outcomes: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class EventStatusInfo:
    value: str
    label: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class EventSourceInfo:
    name: str
    kind: EventKind
    """AUTHORITATIVE follows a wait's `next` edge; HINT its `hint.<source>` edge."""
    correlation_source: str
    payload_model: str | None
    """`package.module:Class` the body validates against, if configured."""
    payload_fields: tuple[str, ...]
    title: str | None = None
    """The plain name of the source (`title` in `event_sources.yaml`)."""
    payload_type: str | None = None
    """The graph type of the body (`<namespace>.<Model>`), when one type of that name is
    registered: what a `WAIT_EVENT`'s `save_as` slot holds."""
    status_field: str | None = None
    statuses: tuple[EventStatusInfo, ...] = ()
    """The values of the body's status field, with their plain labels, in declared order."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CatalogEnums:
    fact_sources: tuple[str, ...]
    freshness_classes: tuple[str, ...]
    target_environments: tuple[str, ...]
    graph_kinds: tuple[str, ...]
    op_classes: tuple[str, ...]
