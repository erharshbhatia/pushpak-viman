"""What a graph may use, for the builder's palettes and forms (`/catalog/*`).

Everything here is read from the registries this process was built with: node spec classes
(and which have an executor), the extension hooks' tools, types and functions, the template
filters, the event sources, and the published subgraph versions of the live graph registry.
Nothing is written; the only storage read is which subgraph versions are still PUBLISHED.

The returned values live in `catalog_views.py`.
"""

import copy
from collections.abc import Callable, Mapping
from typing import cast

from engine.application.builder.catalog_views import (
    CallbackInfo,
    CatalogEnums,
    EventSourceInfo,
    EventStatusInfo,
    FieldInfo,
    FunctionInfo,
    NamedTypeInfo,
    NodeTypeInfo,
    SubgraphInfo,
    ToolInfo,
)
from engine.application.builder.teams import TeamInfo
from engine.domain.facts import FactSource
from engine.domain.graph_record import GraphKindName
from engine.domain.values import JsonValue
from engine.events.sources import EventSourceRegistry
from engine.expr.functions import FunctionRegistry
from engine.graph.compiled import GraphRef
from engine.graph.extensions import GraphExtensions
from engine.graph.registry import GraphRegistry
from engine.graph.spec.common import FieldSpec
from engine.graph.spec.context import FRESHNESS_CLASSES
from engine.graph.spec.graph import GraphSpec
from engine.graph.spec.nodes.base import COMMON_LABELS, SKIP, EdgePolicy, NodeSpecBase
from engine.graph.spec.nodes.registry import node_adapter, node_spec_class, node_types
from engine.graph.templates import DEFAULT_FILTERS
from engine.graph.tools import Callback, OpClass, TargetEnvironment
from engine.graph.types import EnumType, FieldDef, TypeDef
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWorkFactory

PAGE_SIZE = 100

NODE_GROUPS: Mapping[str, str] = {
    "COLLECT": "dialogue",
    "CONFIRM": "dialogue",
    "CHOOSE": "dialogue",
    "INFORM": "dialogue",
    "RESPOND": "dialogue",
    "FETCH": "data",
    "SET": "data",
    "DECIDE": "data",
    "BRANCH": "data",
    "EXTRACT": "ai",
    "AGENT": "ai",
    "ACT": "effect",
    "WAIT_EVENT": "async",
    "WAIT_TIMER": "async",
    "HANDOFF": "async",
    "SUBGRAPH": "hierarchy",
    "COMPLETE": "sink",
    "FAIL": "sink",
}
"""Palette groups, as graph-format §6.4 sections them. A node type registered later without
an entry here is listed under `OTHER_GROUP`."""
OTHER_GROUP = "other"

_TRAITS: tuple[tuple[str, str], ...] = (
    ("IS_SINK", "sink"),
    ("ASKS_QUESTION", "asks_question"),
    ("IS_WAIT", "wait"),
    ("PAUSES", "pauses"),
    ("IS_CONFIRMATION", "confirmation"),
    ("COUNTS_AS_BOUND", "bounded"),
    ("BOUNDS_BY_GUARD", "bounds_by_guard"),
)


class CatalogService:
    def __init__(
        self,
        *,
        extensions: GraphExtensions,
        registry: GraphRegistry,
        event_sources: EventSourceRegistry,
        teams: tuple[TeamInfo, ...] = (),
        runnable_node_types: frozenset[str],
        uow_factory: UnitOfWorkFactory,
        tenant_id: str,
        template_filters: frozenset[str] = DEFAULT_FILTERS,
    ) -> None:
        """`extensions` is filled by the same hooks as the validation environment;
        `runnable_node_types` is the executor registry's `node_types()`."""
        self._extensions = extensions
        self._registry = registry
        self._event_sources = event_sources
        self._teams = teams
        self._runnable = runnable_node_types
        self._uow_factory = uow_factory
        self._tenant_id = tenant_id
        self._filters = template_filters
        self._schemas: dict[str, dict[str, JsonValue]] = {}
        """JSON Schemas built so far (static per process: the spec classes never change)."""

    def node_types(self) -> tuple[NodeTypeInfo, ...]:
        """Every registered node type, by name."""
        infos: list[NodeTypeInfo] = []
        for name in sorted(node_types()):
            spec = node_spec_class(name)
            if spec is not None:
                infos.append(self._node_type(name, spec))
        return tuple(infos)

    def node_type_schema(self, node_type: str) -> dict[str, JsonValue] | None:
        """JSON Schema of one node type's form (None for an unknown type)."""
        spec = node_spec_class(node_type)
        if spec is None:
            return None
        return self._cached(
            f"node:{node_type}",
            lambda: cast(dict[str, JsonValue], spec.model_json_schema(by_alias=True)),
        )

    def graph_schema(self) -> dict[str, JsonValue]:
        """JSON Schema of a whole graph document. `GraphSpec` types `nodes` by the common
        base class, so its entries are replaced by the discriminated union of every node
        type (the union parsing uses)."""
        return self._cached("graph", _graph_schema)

    def _cached(self, key: str, build: Callable[[], dict[str, JsonValue]]) -> dict[str, JsonValue]:
        """A copy of the schema under `key`, built once per service (callers may mutate it)."""
        if key not in self._schemas:
            self._schemas[key] = build()
        return copy.deepcopy(self._schemas[key])

    def tools(self) -> tuple[ToolInfo, ...]:
        """Built-in and connector operations, by name, with readiness in each environment and
        the business error codes each declares."""
        catalog = self._extensions.tools
        infos: list[ToolInfo] = []
        for name in sorted(catalog.names()):
            tool = catalog.get(name)
            if tool is None:
                continue
            infos.append(
                ToolInfo(
                    name=tool.name,
                    package=tool.package,
                    op_class=tool.op_class,
                    inputs=_fields(tool.inputs),
                    output=str(tool.output) if tool.output is not None else None,
                    readiness={env: tool.readiness_in(env) for env in TargetEnvironment},
                    business_errors=tuple(sorted(tool.business_errors)),
                    title=tool.title,
                    description=tool.description,
                    group=tool.group,
                    identity_inputs=tool.identity_inputs,
                    business_error_labels=dict(tool.business_error_labels),
                    callbacks=tuple(self._callback(callback) for callback in tool.callbacks),
                )
            )
        return tuple(infos)

    def _callback(self, callback: Callback) -> CallbackInfo:
        source = self._event_sources.get(callback.source)
        return CallbackInfo(
            source=callback.source,
            reference=callback.reference,
            title=source.spec.title if source is not None else None,
        )

    def types(self) -> tuple[NamedTypeInfo, ...]:
        """Named types (`engine.*` and each connector's) with their fields."""
        return tuple(
            NamedTypeInfo(
                name=definition.qualified_name,
                namespace=definition.qualified_name.partition(".")[0],
                fields=_fields(definition.fields),
            )
            for definition in self._extensions.types.definitions()
        )

    def functions(self) -> tuple[FunctionInfo, ...]:
        """Custom expression functions (graph-format §5.3), by name."""
        return _functions(self._extensions.functions)

    def filters(self) -> tuple[str, ...]:
        """Template filters of the restricted sandbox (graph-format §8)."""
        return tuple(sorted(self._filters))

    async def subgraphs(self) -> tuple[SubgraphInfo, ...]:
        """PUBLISHED subgraph versions a new graph may pin, with their interface. A version
        the registry has not loaded (not yet reloaded, or broken) is left out."""
        refs = await self._published_subgraph_refs()
        infos: list[SubgraphInfo] = []
        for ref in sorted(refs):
            graph = self._registry.get(ref)
            if graph is None or graph.is_root:
                continue
            interface = graph.spec.interface
            infos.append(
                SubgraphInfo(
                    ref=str(ref),
                    graph_id=ref.id,
                    version=ref.version,
                    title=graph.spec.graph.title,
                    description=graph.spec.graph.description,
                    inputs=_spec_fields(interface.inputs if interface else {}),
                    outputs=_spec_fields(interface.outputs if interface else {}),
                    outcomes=tuple(interface.outcomes) if interface else (),
                )
            )
        return tuple(infos)

    def teams(self) -> tuple[TeamInfo, ...]:
        """The configured hand-off teams, in file order."""
        return self._teams

    def event_sources(self) -> tuple[EventSourceInfo, ...]:
        """Configured webhook sources for `WAIT_EVENT.source` and `hints`, by name, with the
        graph type of their body and their status values in plain words."""
        return describe_event_sources(self._event_sources, self._extensions.types.definitions())

    def enums(self) -> CatalogEnums:
        return CatalogEnums(
            fact_sources=tuple(source.value for source in FactSource),
            freshness_classes=tuple(sorted(FRESHNESS_CLASSES)),
            target_environments=tuple(env.value for env in TargetEnvironment),
            graph_kinds=tuple(kind.value for kind in GraphKindName),
            op_classes=tuple(op.value for op in OpClass),
        )

    def _node_type(self, name: str, spec: type[NodeSpecBase]) -> NodeTypeInfo:
        policy = _static_edge_policy(spec)
        return NodeTypeInfo(
            type=name,
            group=NODE_GROUPS.get(name, OTHER_GROUP),
            traits=tuple(trait for flag, trait in _TRAITS if getattr(spec, flag)),
            required_edges=tuple(sorted(policy.required)),
            optional_edges=tuple(sorted(policy.optional)),
            optional_edge_prefixes=policy.optional_prefixes,
            any_label=policy.any_label,
            common_edges=tuple(sorted(COMMON_LABELS | {SKIP})),
            runnable=name in self._runnable,
        )

    async def _published_subgraph_refs(self) -> set[GraphRef]:
        refs: set[GraphRef] = set()
        async with self._uow_factory() as uow:
            after: Cursor | None = None
            while True:
                page = await uow.graphs.list_published(
                    self._tenant_id, limit=PAGE_SIZE, after=after
                )
                refs.update(
                    GraphRef(row.graph_id, row.version)
                    for row in page.items
                    if row.kind is GraphKindName.SUBGRAPH
                )
                if page.next_cursor is None:
                    return refs
                after = page.next_cursor


class _NoGraph:
    """Graph facts for a node type seen without a graph: no subgraph is known."""

    declared_slots: frozenset[str] = frozenset()

    def subgraph_outcomes(self, ref: str) -> frozenset[str] | None:
        return None

    def subgraph_outputs(self, ref: str, outcome: str) -> frozenset[str] | None:
        return None


def _static_edge_policy(spec: type[NodeSpecBase]) -> EdgePolicy:
    """The edge policy of a node with only its defaults set (required fields empty): the
    labels that do not depend on the node's own config."""
    blank: dict[str, object] = {
        name: None for name, field in spec.model_fields.items() if field.is_required()
    }
    blank["type"] = spec.NODE_TYPE
    # The pydantic plugin types `model_construct` by the base class's fields; a node type's
    # own required fields are set to None here on purpose (they are never read).
    construct = cast(Callable[..., NodeSpecBase], spec.model_construct)
    return construct(**blank).edge_policy(_NoGraph())


def _fields(fields: Mapping[str, FieldDef]) -> tuple[FieldInfo, ...]:
    return tuple(
        FieldInfo(
            name=name,
            type=str(field.type),
            required=field.required,
            title=field.title,
            description=field.description,
            enum_labels=dict(field.enum_labels),
        )
        for name, field in sorted(fields.items())
    )


def describe_event_sources(
    registry: EventSourceRegistry, types: tuple[TypeDef, ...]
) -> tuple[EventSourceInfo, ...]:
    infos: list[EventSourceInfo] = []
    for name in registry.names():
        source = registry.get(name)
        if source is None:
            continue
        model = source.body_model
        matches = [
            definition
            for definition in types
            if model is not None and definition.qualified_name.partition(".")[2] == model.__name__
        ]
        payload = matches[0] if len(matches) == 1 else None
        infos.append(
            EventSourceInfo(
                name=name,
                kind=source.kind,
                correlation_source=source.correlation_source,
                payload_model=source.spec.model,
                payload_fields=tuple(model.model_fields) if model is not None else (),
                title=source.spec.title,
                payload_type=payload.qualified_name if payload is not None else None,
                status_field=source.status_field,
                statuses=_statuses(payload, source.status_field),
            )
        )
    return tuple(infos)


def _statuses(payload: TypeDef | None, status_field: str | None) -> tuple[EventStatusInfo, ...]:
    """The values of the payload's status field, in declared order, with their labels."""
    field = payload.fields.get(status_field) if payload and status_field else None
    if field is None or not isinstance(field.type, EnumType):
        return ()
    return tuple(
        EventStatusInfo(value=value, label=field.enum_labels.get(value))
        for value in field.type.values
    )


def _spec_fields(fields: Mapping[str, FieldSpec]) -> tuple[FieldInfo, ...]:
    return tuple(
        FieldInfo(name=name, type=field.type, required=field.required)
        for name, field in sorted(fields.items())
    )


def _functions(registry: FunctionRegistry) -> tuple[FunctionInfo, ...]:
    infos: list[FunctionInfo] = []
    for name in sorted(registry.names()):
        function = registry.get(name)
        if function is None:
            continue
        infos.append(
            FunctionInfo(
                name=function.name,
                arity=function.arity,
                namespace=function.namespace,
                may_return_unknown=function.may_return_unknown,
                doc=function.doc.strip(),
            )
        )
    return tuple(infos)


def _graph_schema() -> dict[str, JsonValue]:
    schema = GraphSpec.model_json_schema(by_alias=True)
    nodes = node_adapter().json_schema(by_alias=True)
    definitions = {**schema.get("$defs", {}), **nodes.pop("$defs", {})}
    definitions.pop("NodeSpecBase", None)
    schema["$defs"] = definitions
    schema["properties"]["nodes"]["additionalProperties"] = nodes
    return cast(dict[str, JsonValue], schema)
