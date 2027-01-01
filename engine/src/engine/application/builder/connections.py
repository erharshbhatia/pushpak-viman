"""The builder's Connections page: which systems the
tools talk to, what each offers, which graphs use it, and a reachability probe. Read only.

Connections are deployment configuration (`RE_TOOLS__CONNECTORS`, `RE_TOOLS__EXTENSION_HOOKS`
and each connector's own settings), read at startup. This service reports what this process
was built with and never a secret: a connector describes itself through
`Connector.connection_description()` (an endpoint origin, a credentials boolean), and the
endpoint and environment are checked again here before they leave. The probe calls only the
connector's `@health_check` (READ, side-effect free, not a graph tool), under a short timeout;
a connector without one is `not_supported`, and no operation is ever called.
"""

import asyncio
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from pydantic import ValidationError

from engine.application.builder.catalog_views import FieldInfo
from engine.application.builder.results import Missing
from engine.application.builder.world import live_active
from engine.domain.clock import Clock
from engine.domain.graph_record import GraphStatus, PublishedGraph
from engine.domain.values import JsonValue
from engine.graph.extensions import GraphExtensions
from engine.graph.spec.nodes.registry import node_adapter
from engine.graph.tools import OpClass, Readiness, TargetEnvironment
from engine.graph.types import FieldDef
from engine.observability.logging import get_logger
from engine.persistence.ports.results import Cursor
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.tools.catalog import tool_signature
from engine.tools.endpoints import endpoint_origin
from engine.tools.errors import ToolError
from engine.tools.sdk import Connector, OperationSpec

log = get_logger(__name__)

PAGE_SIZE = 100
PROBE_TIMEOUT_S = 3.0
"""Upper bound of one probe, whatever the connector's health check declares."""
_ENVIRONMENT = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class ProbeStatus(StrEnum):
    REACHABLE = "reachable"
    UNREACHABLE = "unreachable"
    NOT_SUPPORTED = "not_supported"


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationInfo:
    name: str
    op_class: OpClass
    inputs: tuple[FieldInfo, ...]
    output: str | None
    readiness: Mapping[TargetEnvironment, Readiness]
    ready_here: bool
    """Ready (or accepted as assumed) in this process's `RE_TOOLS__TARGET`."""
    freshness: str
    timeout_s: float
    error_codes: tuple[str, ...] = ()
    """Business error codes the operation declares (none declare any yet)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class VersionUse:
    """A stored version (PUBLISHED or RETIRED) that lists the connector or calls its tools."""

    graph_id: str
    version: int
    status: GraphStatus
    is_active: bool
    declared: bool
    """The connector is listed in `graph.connectors`."""
    nodes: tuple[str, ...]
    """Nodes that call one of its tools, in node order."""

    @property
    def ref(self) -> str:
        return f"{self.graph_id}@{self.version}"


@dataclass(frozen=True, slots=True, kw_only=True)
class DraftUse:
    graph_id: str
    revision: int
    declared: bool
    nodes: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class ConnectionInfo:
    id: str
    """The connector's package (`graph.connectors` entry, tool and type namespace)."""
    title: str
    module: str
    """Where the connector class lives (`package.module.Class`)."""
    environment: str | None
    endpoint: str | None
    """Origin only: `scheme://host[:port]`."""
    credentials_configured: bool | None
    """None: the connector uses no credentials."""
    health_check: str | None
    """The name of the connector's health check; None: the probe is not supported."""
    operations: tuple[OperationInfo, ...]
    types: tuple[str, ...]
    extension_hooks: tuple[str, ...]
    versions: tuple[VersionUse, ...] = ()
    drafts: tuple[DraftUse, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Connections:
    target: TargetEnvironment
    connectors: tuple[ConnectionInfo, ...]
    extension_hooks: tuple[str, ...]
    """Every extension hook this process loaded (`RE_TOOLS__EXTENSION_HOOKS`)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ProbeResult:
    id: str
    status: ProbeStatus
    reachable: bool | None
    latency_ms: int | None
    error_class: str | None
    """A category (`TRANSIENT`, `AUTH`, `TIMEOUT`, `ERROR`), never the provider's text."""
    check: str | None
    checked_at: datetime


@dataclass(slots=True)
class _Use:
    declared: bool = False
    nodes: list[str] = field(default_factory=list)


class ConnectionsService:
    def __init__(
        self,
        *,
        connectors: Sequence[Connector],
        extensions: GraphExtensions,
        extension_hooks: Sequence[str],
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        tenant_id: str,
        target: TargetEnvironment,
    ) -> None:
        self._connectors = {c.package: c for c in connectors}
        self._extensions = extensions
        self._hooks = tuple(extension_hooks)
        self._uow_factory = uow_factory
        self._clock = clock
        self._tenant_id = tenant_id
        self._target = target

    async def overview(self) -> Connections:
        """Every connector this process runs, by id, with the stored graphs that use it."""
        tool_packages = {
            spec.name: package
            for package, connector in self._connectors.items()
            for spec in connector.operation_specs()
            if spec.graph_visible
        }
        versions, drafts = await self._uses(tool_packages)
        infos = tuple(
            self._info(
                connector,
                versions=tuple(u for u in versions if u[0] == package),
                drafts=tuple(u for u in drafts if u[0] == package),
            )
            for package, connector in sorted(self._connectors.items())
        )
        return Connections(target=self._target, connectors=infos, extension_hooks=self._hooks)

    async def probe(self, connector_id: str) -> ProbeResult | Missing:
        """Run the connector's health check once (at most `PROBE_TIMEOUT_S`)."""
        connector = self._connectors.get(connector_id)
        if connector is None:
            return Missing(f"no connector {connector_id!r} is installed")
        check = connector.bound_health_check()
        started = self._clock.now()
        if check is None or check.spec.op_class is not OpClass.READ:
            return ProbeResult(
                id=connector_id,
                status=ProbeStatus.NOT_SUPPORTED,
                reachable=None,
                latency_ms=None,
                error_class=None,
                check=None,
                checked_at=started,
            )
        error_class: str | None
        try:
            async with asyncio.timeout(min(check.spec.timeout_s, PROBE_TIMEOUT_S)):
                outcome = await check.handler()
            error_class = outcome.category.value if isinstance(outcome, ToolError) else None
        except TimeoutError:
            error_class = "TIMEOUT"
        except Exception as error:
            # A faulty health check must not answer 500 or leak its message (it may hold a URL).
            log.warning(
                "builder.connection.probe_failed",
                connector=connector_id,
                error=type(error).__name__,
            )
            error_class = "ERROR"
        finished = self._clock.now()
        return ProbeResult(
            id=connector_id,
            status=ProbeStatus.UNREACHABLE if error_class else ProbeStatus.REACHABLE,
            reachable=error_class is None,
            latency_ms=max(0, round((finished - started).total_seconds() * 1000)),
            error_class=error_class,
            check=check.spec.name,
            checked_at=finished,
        )

    def _info(
        self,
        connector: Connector,
        *,
        versions: tuple[tuple[str, VersionUse], ...],
        drafts: tuple[tuple[str, DraftUse], ...],
    ) -> ConnectionInfo:
        package = connector.package
        description = connector.connection_description()
        check = connector.bound_health_check()
        top = type(connector).__module__.partition(".")[0]
        return ConnectionInfo(
            id=package,
            title=description.title,
            module=f"{type(connector).__module__}.{type(connector).__qualname__}",
            environment=_safe_environment(description.environment),
            # Checked again here: whatever a connector reports, only an origin leaves.
            endpoint=endpoint_origin(description.endpoint),
            credentials_configured=description.credentials_configured,
            health_check=check.spec.name if check is not None else None,
            operations=tuple(
                self._operation(spec, package)
                for spec in connector.operation_specs()
                if spec.graph_visible
            ),
            types=tuple(
                sorted(
                    d.qualified_name
                    for d in self._extensions.types.definitions()
                    if d.qualified_name.partition(".")[0] == package
                )
            ),
            extension_hooks=tuple(
                h for h in self._hooks if h.partition(".")[0].partition(":")[0] == top
            ),
            versions=tuple(use for _, use in versions),
            drafts=tuple(use for _, use in drafts),
        )

    def _operation(self, spec: OperationSpec, package: str) -> OperationInfo:
        signature = tool_signature(spec, package)
        return OperationInfo(
            name=spec.name,
            op_class=spec.op_class,
            inputs=_fields(signature.inputs),
            output=str(signature.output) if signature.output is not None else None,
            readiness={env: signature.readiness_in(env) for env in TargetEnvironment},
            ready_here=self._target.accepts(signature.readiness_in(self._target)),
            freshness=spec.freshness.value,
            timeout_s=spec.timeout_s,
        )

    async def _uses(
        self, tool_packages: Mapping[str, str]
    ) -> tuple[list[tuple[str, VersionUse]], list[tuple[str, DraftUse]]]:
        versions: list[tuple[str, VersionUse]] = []
        drafts: list[tuple[str, DraftUse]] = []
        async with self._uow_factory() as uow:
            active = await live_active(uow, self._tenant_id)
            async for row in _all_versions(uow, self._tenant_id):
                for package, use in connector_uses(row.spec, tool_packages).items():
                    versions.append(
                        (
                            package,
                            VersionUse(
                                graph_id=row.graph_id,
                                version=row.version,
                                status=row.status,
                                is_active=active.get(row.graph_id) == row.version,
                                declared=use.declared,
                                nodes=tuple(use.nodes),
                            ),
                        )
                    )
            after: Cursor | None = None
            while True:
                page = await uow.graph_drafts.list_drafts(
                    self._tenant_id, limit=PAGE_SIZE, after=after
                )
                for draft in page.items:
                    for package, use in connector_uses(draft.spec, tool_packages).items():
                        drafts.append(
                            (
                                package,
                                DraftUse(
                                    graph_id=draft.graph_id,
                                    revision=draft.revision,
                                    declared=use.declared,
                                    nodes=tuple(use.nodes),
                                ),
                            )
                        )
                if page.next_cursor is None:
                    break
                after = page.next_cursor
        return versions, drafts


async def _all_versions(uow: UnitOfWork, tenant_id: str) -> AsyncIterator[PublishedGraph]:
    after: Cursor | None = None
    while True:
        page = await uow.graphs.list_resolvable(tenant_id, limit=PAGE_SIZE, after=after)
        for row in page.items:
            yield row
        if page.next_cursor is None:
            return
        after = page.next_cursor


def connector_uses(
    spec: Mapping[str, JsonValue], tool_packages: Mapping[str, str]
) -> dict[str, _Use]:
    """Per connector package: whether `spec` lists it in `graph.connectors`, and the nodes that
    call its tools. Read leniently, as a draft being edited may not validate: a node that does
    not parse is skipped, the rest still count."""
    uses: dict[str, _Use] = {}
    header = spec.get("graph")
    listed = header.get("connectors") if isinstance(header, dict) else None
    if isinstance(listed, list):
        for package in listed:
            if isinstance(package, str):
                uses.setdefault(package, _Use()).declared = True
    raw_nodes = spec.get("nodes")
    if isinstance(raw_nodes, dict):
        adapter = node_adapter()
        for node_id, raw in raw_nodes.items():
            try:
                node = adapter.validate_python(raw)
            except ValidationError:
                continue
            for package in dict.fromkeys(
                tool_packages[use.tool] for use in node.tool_uses() if use.tool in tool_packages
            ):
                uses.setdefault(package, _Use()).nodes.append(str(node_id))
    return uses


def _fields(fields: Mapping[str, FieldDef]) -> tuple[FieldInfo, ...]:
    return tuple(
        FieldInfo(
            name=name,
            type=str(definition.type),
            required=definition.required,
            title=definition.title,
            description=definition.description,
            enum_labels=dict(definition.enum_labels),
        )
        for name, definition in sorted(fields.items())
    )


def _safe_environment(environment: str | None) -> str | None:
    """Only a short lower-case token (`mock`, `uat`, `prod`) is shown; anything else is None."""
    if environment is None or not _ENVIRONMENT.match(environment):
        return None
    return environment
