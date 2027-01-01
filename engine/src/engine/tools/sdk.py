"""Connector SDK: how a connector package declares its operations.

A connector is a class deriving from `Connector` whose async methods are marked with
`@operation(...)`. Each mark carries the operation's contract (`OperationSpec`): name, class,
freshness, request and response types, timeout, retry policy, reconcile method, and
readiness per environment. The gateway (`engine.tools.gateway`) runs every call through its
pipeline; the connector method only performs the call and returns an `OperationOutcome`.

Specs are readable from the class without an instance, so the graph validator's tool catalog
(`ToolSignature`s) is derived from the same declarations the gateway executes.

What the builder shows an author is declared here too, all optional: an operation's
`title` (the business action), `description`, `group`, `identity_inputs` and
`business_error_labels`; an input's label and help are the request model's
`Field(title=..., description=...)`; an enum's value labels are `@value_labels({...})` on the
enum class. The status updates a write starts are its `callbacks` (`Callback(source, reference)`),
from which the engine derives the `ACT` correlation.
"""

from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from types import MappingProxyType, UnionType
from typing import Any, ClassVar, Protocol, Union, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel
from pydantic.config import JsonDict

from engine.domain.chat_signals import ChatSignalsHook
from engine.domain.conversation import ContactInfo, ConversationId
from engine.domain.guardrails import GuardrailRulesSource
from engine.domain.traversal_export import TraversalExportHook
from engine.domain.traversal_notice import TraversalNoticeHook
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue
from engine.graph.model_types import ENUM_LABELS_ATTRIBUTE
from engine.graph.tools import Callback, OpClass, Readiness, TargetEnvironment
from engine.tools.errors import ToolError

__all__ = [
    "NO_RETRY",
    "PII",
    "BoundHealthCheck",
    "BoundOperation",
    "Callback",
    "Connector",
    "ConnectorDescription",
    "Freshness",
    "HealthCheckSpec",
    "HealthOutcome",
    "InboundSessionBinding",
    "InboundSessionBindingResult",
    "OpClass",
    "OperationContext",
    "OperationHandler",
    "OperationMethod",
    "OperationOutcome",
    "OperationSpec",
    "RawResponse",
    "Readiness",
    "ReconcileHandler",
    "RetryPolicy",
    "SnapshotRead",
    "TargetEnvironment",
    "assumed_contract",
    "health_check",
    "operation",
    "ready_everywhere",
    "value_labels",
]

_SPEC_ATTRIBUTE = "__operation_spec__"
_HEALTH_ATTRIBUTE = "__health_check_spec__"

PII: JsonDict = {"pii": True}
"""Mark a request/response model field as personal data: `Field(json_schema_extra=PII)`.
Its value is redacted from the evidence stored on `tool_call` rows."""


class Freshness(StrEnum):
    """How stale a READ result may be; drives the cache (not implemented yet)."""

    REALTIME = "REALTIME"
    NEAR = "NEAR"
    SLOW = "SLOW"
    STATIC = "STATIC"
    NONE = "NONE"
    """Writes and compute-only operations: never cached."""


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Retries for READ operations on TRANSIENT / RATE_LIMITED failures (writes never retry)."""

    max_attempts: int = 3
    base_delay_s: float = 0.2
    max_delay_s: float = 2.0

    def delay_before(self, attempt: int) -> float:
        """Backoff before attempt `attempt` (2, 3, ...): exponential, capped."""
        return float(min(self.max_delay_s, self.base_delay_s * 2 ** (attempt - 2)))


NO_RETRY = RetryPolicy(max_attempts=1)


def ready_everywhere() -> Mapping[TargetEnvironment, Readiness]:
    return dict.fromkeys(TargetEnvironment, Readiness.READY)


def assumed_contract() -> Mapping[TargetEnvironment, Readiness]:
    """An operation built against a contract we wrote (mock only): runs in `local`, blocked by
    V014 in `uat` and `prod` until the provider confirms the real API."""
    return dict.fromkeys(TargetEnvironment, Readiness.ASSUMED)


@dataclass(frozen=True, slots=True)
class RawResponse:
    """What an operation returns on success, before the gateway validates it against
    `OperationSpec.response`. `evidence` is the raw provider body, kept for the audit trail."""

    data: object
    evidence: object = None
    status_code: int | None = None


type OperationOutcome = RawResponse | ToolError
type OperationMethod = Callable[..., Awaitable[OperationOutcome]]
"""An `@operation`-marked connector method: `async (self, request, context) -> outcome`."""


@dataclass(frozen=True, slots=True)
class SnapshotRead:
    section: str
    resolve: Callable[[BaseModel, JsonValue], object | None]


@dataclass(frozen=True, slots=True)
class OperationSpec:
    """The contract of one operation (graph-visible name, class, types, policies)."""

    name: str
    op_class: OpClass
    request: type[BaseModel]
    response: Any
    """The success data type: a Pydantic model, `list[Model]`, an enum, or None (no data)."""
    freshness: Freshness = Freshness.NONE
    timeout_s: float = 10.0
    retry: RetryPolicy = NO_RETRY
    reconcile: str | None = None
    """Name of the connector method that settles an UNKNOWN write outcome (ACT protocol)."""
    readiness: Mapping[TargetEnvironment, Readiness] = field(default_factory=ready_everywhere)
    absent_is_unknown: bool = False
    """Omit `None` fields from the result, so graphs read them as `UNKNOWN` (compute-only
    operations whose `None` means "could not be computed", X-7)."""
    business_errors: frozenset[str] = frozenset()
    """The stable `business_reason` codes the operation may return, which graphs route on as
    `business_error.<CODE>`. Empty means "not declared": no checks."""
    title: str | None = None
    """The business action in plain words ("Check if a complaint can be raised")."""
    description: str | None = None
    group: str | None = None
    """The area of the provider's system the builder lists it under ("Complaints")."""
    identity_inputs: tuple[str, ...] = ()
    """For a READ: the request fields that decide whose data it returns. An `AGENT` may use the
    operation only with each of them bound by the workflow (V044); a `FETCH` is not affected.
    For a write: the fields that make one call a different effect from another (the basis of a
    duplicate-prevention key), as advisory metadata: the ACT key is still the graph's."""
    business_error_labels: Mapping[str, str] = field(default_factory=dict)
    """A plain sentence per declared business error code."""
    callbacks: tuple[Callback, ...] = ()
    """Writes only: the status updates the write starts. An `ACT` without
    `correlate` registers each `(source, result.<reference>)` after a confirmed write."""
    per_visit_key: bool = False
    """Scope the graph's idempotency key to a visit for visit-specific idempotent effects."""
    graph_visible: bool = True
    """Whether graph nodes may call this operation."""
    snapshot_read: SnapshotRead | None = None
    invalidates_snapshot: frozenset[str] = frozenset()
    turn_reuse: bool | None = None
    """READs only: whether a result may answer the same request again while one turn is
    handled. None follows `freshness`: `NEAR`, `SLOW` and `STATIC` are reused,
    `REALTIME` and `NONE` are not. True opts a `REALTIME` read in; False opts any read out.
    Reuse is keyed by turn, case and request only (a turn fixes the conversation and its
    contact): a reused read must depend on nothing else, such as the calling node or the
    time, or set False."""

    def __post_init__(self) -> None:
        if self.op_class is OpClass.WRITE_RECONCILABLE and not self.reconcile:
            raise ValueError(f"{self.name}: WRITE_RECONCILABLE needs a reconcile method")
        if self.op_class.is_write and self.retry.max_attempts > 1:
            raise ValueError(f"{self.name}: writes never retry blindly")
        if self.per_visit_key and self.op_class is not OpClass.WRITE_IDEMPOTENT:
            raise ValueError(f"{self.name}: visit keys require WRITE_IDEMPOTENT")
        if self.snapshot_read is not None and self.op_class is not OpClass.READ:
            raise ValueError(f"{self.name}: only a READ can use a snapshot")
        if self.invalidates_snapshot and not self.op_class.is_write:
            raise ValueError(f"{self.name}: only a write can invalidate snapshot sections")
        if self.turn_reuse is not None and self.op_class is not OpClass.READ:
            raise ValueError(f"{self.name}: only a READ can be reused within a turn")
        fields = {info.alias or name for name, info in self.request.model_fields.items()}
        unknown = [name for name in self.identity_inputs if name not in fields]
        if unknown:
            raise ValueError(f"{self.name}: identity inputs {unknown} are not request fields")
        undeclared = sorted(set(self.business_error_labels) - self.business_errors)
        if undeclared:
            raise ValueError(f"{self.name}: labels for undeclared business errors {undeclared}")
        self._check_callbacks()

    def _check_callbacks(self) -> None:
        if not self.callbacks:
            return
        if not self.op_class.is_write:
            raise ValueError(f"{self.name}: only a write declares callbacks")
        sources = [callback.source for callback in self.callbacks]
        if len(set(sources)) != len(sources):
            raise ValueError(f"{self.name}: two callbacks on one source")
        for callback in self.callbacks:
            if not _has_field(self.response, callback.path):
                raise ValueError(
                    f"{self.name}: callback reference {callback.reference!r} is not a field "
                    "of the response"
                )


@dataclass(frozen=True, slots=True)
class OperationContext:
    """Per-call facts an operation may need besides its request.

    `idempotency_key` is the ACT key (tenant-namespaced); connectors whose provider has
    no idempotency support embed it so `reconcile` can find the effect later."""

    idempotency_key: str | None = None
    case_id: UUID | None = None
    turn_id: TurnId | None = None
    conversation_id: ConversationId | None = None
    """Trusted caller scope; connector request fields must not select another conversation."""
    contact: ContactInfo | None = field(default=None, repr=False)
    """Server-side contact for that conversation. Treat as personal data."""
    caller_address: str | None = field(default=None, repr=False)
    """The channel-verified address of the customer being served, or None when no customer is
    (a health check, a recovery). Request fields can hold what a customer typed: a connector
    decides whose data it may touch by this and by nothing in the request. Personal data."""
    turn_session_id: str | None = None
    """The channel platform's session (one chat) of the turn being handled, for linking what a
    connector records to that chat; None when the turn has none."""


class OperationHandler(Protocol):
    def __call__(
        self, request: Any, context: OperationContext, /
    ) -> Awaitable[OperationOutcome]: ...


class ReconcileHandler(Protocol):
    """Settle an UNKNOWN write outcome (declared by name on the write's spec; the ACT
    protocol calls it with the original request and the same context).

    Returns `RawResponse` when the effect is found (CONFIRMED); `ToolError(NOT_FOUND)` when
    the provider shows it certainly did not happen; any other `ToolError` = still unknown."""

    def __call__(
        self, request: Any, context: OperationContext, /
    ) -> Awaitable[OperationOutcome]: ...


def operation(
    name: str,
    *,
    op_class: OpClass,
    request: type[BaseModel],
    response: Any,
    freshness: Freshness = Freshness.NONE,
    timeout_s: float = 10.0,
    retry: RetryPolicy | None = None,
    reconcile: str | None = None,
    readiness: Mapping[TargetEnvironment, Readiness] | None = None,
    absent_is_unknown: bool = False,
    business_errors: Iterable[str] = (),
    title: str | None = None,
    description: str | None = None,
    group: str | None = None,
    identity_inputs: Iterable[str] = (),
    business_error_labels: Mapping[str, str] | None = None,
    callbacks: Iterable[Callback] = (),
    per_visit_key: bool = False,
    graph_visible: bool = True,
    snapshot_read: SnapshotRead | None = None,
    invalidates_snapshot: Iterable[str] = (),
    turn_reuse: bool | None = None,
) -> Callable[[OperationMethod], OperationMethod]:
    """Mark a connector method as an operation. READs default to `RetryPolicy()`;
    `business_errors` declares the codes a graph may route on; `title`,
    `description`, `group`, `identity_inputs` and `business_error_labels` are what the
    builder shows; `callbacks` the status updates a write starts."""
    spec = OperationSpec(
        name=name,
        op_class=op_class,
        request=request,
        response=response,
        freshness=freshness,
        timeout_s=timeout_s,
        retry=retry if retry is not None else _default_retry(op_class),
        reconcile=reconcile,
        readiness=readiness if readiness is not None else ready_everywhere(),
        absent_is_unknown=absent_is_unknown,
        business_errors=frozenset(business_errors),
        title=title,
        description=description,
        group=group,
        identity_inputs=tuple(identity_inputs),
        business_error_labels=MappingProxyType(dict(business_error_labels or {})),
        callbacks=tuple(callbacks),
        per_visit_key=per_visit_key,
        graph_visible=graph_visible,
        snapshot_read=snapshot_read,
        invalidates_snapshot=frozenset(invalidates_snapshot),
        turn_reuse=turn_reuse,
    )

    def mark(method: OperationMethod) -> OperationMethod:
        setattr(method, _SPEC_ATTRIBUTE, spec)
        return method

    return mark


def value_labels[E: type[Enum]](labels: Mapping[str, str]) -> Callable[[E], E]:
    """Class decorator: a plain label for every value of an enum, shown by the builder
    instead of the raw value. Every member needs exactly one label."""

    def label(enum: E) -> E:
        values = {str(member.value) for member in enum}
        missing, extra = sorted(values - set(labels)), sorted(set(labels) - values)
        if missing or extra:
            raise ValueError(f"{enum.__name__}: labels missing for {missing}, unknown {extra}")
        setattr(enum, ENUM_LABELS_ATTRIBUTE, MappingProxyType(dict(labels)))
        return enum

    return label


def _has_field(annotation: Any, path: tuple[str, ...]) -> bool:
    """Whether `path` names a field of the response model (walking nested models)."""
    current = annotation
    for name in path:
        if not (isinstance(current, type) and issubclass(current, BaseModel)):
            return False
        fields = {info.alias or key: info for key, info in current.model_fields.items()}
        info = fields.get(name)
        if info is None:
            return False
        current = _unwrap_optional(info.annotation)
    return True


def _unwrap_optional(annotation: Any) -> Any:
    members = [a for a in get_args(annotation) if a is not type(None)]
    if get_origin(annotation) in (Union, UnionType) and len(members) == 1:
        return members[0]
    return annotation


def _default_retry(op_class: OpClass) -> RetryPolicy:
    return NO_RETRY if op_class.is_write else RetryPolicy()


@dataclass(frozen=True, slots=True, kw_only=True)
class ConnectorDescription:
    """What a connector reports about itself for the builder's Connections page.

    It must never carry a secret: `endpoint` is an origin only (`scheme://host[:port]`, see
    `engine.tools.endpoints.endpoint_origin`), and credentials are reported as a boolean."""

    title: str
    environment: str | None = None
    """The provider environment the connector talks to (`mock`, `uat`, `prod`, ...), when it
    knows; None: not reported."""
    endpoint: str | None = None
    credentials_configured: bool | None = None
    """None: the connector uses no credentials (e.g. the engine-hosted tools)."""


type HealthOutcome = ToolError | None
"""A health check's result: None when the provider answered, else why it did not."""
type HealthMethod = Callable[[Any], Awaitable[HealthOutcome]]
"""A `@health_check`-marked connector method: `async (self) -> HealthOutcome`."""


@dataclass(frozen=True, slots=True)
class HealthCheckSpec:
    """A connector's reachability check (the status probe). It is READ and side-effect
    free by contract, is not a graph tool (graphs cannot call it), and the builder's probe
    calls nothing else: a connector without one reports `not_supported`."""

    name: str
    timeout_s: float = 2.0
    op_class: OpClass = OpClass.READ

    def __post_init__(self) -> None:
        if self.op_class is not OpClass.READ:
            raise ValueError(f"{self.name}: a health check is READ and side-effect free")


class HealthHandler(Protocol):
    def __call__(self) -> Awaitable[HealthOutcome]: ...


@dataclass(frozen=True, slots=True)
class BoundHealthCheck:
    spec: HealthCheckSpec
    handler: HealthHandler


def health_check(name: str, *, timeout_s: float = 2.0) -> Callable[[HealthMethod], HealthMethod]:
    """Mark a connector method as its health check (at most one per connector class)."""
    spec = HealthCheckSpec(name=name, timeout_s=timeout_s)

    def mark(method: HealthMethod) -> HealthMethod:
        setattr(method, _HEALTH_ATTRIBUTE, spec)
        return method

    return mark


@dataclass(frozen=True, slots=True)
class BoundOperation:
    """An operation of a connector instance: its spec, handler, and reconcile handler."""

    spec: OperationSpec
    package: str
    handler: OperationHandler
    reconciler: ReconcileHandler | None = None


class InboundSessionBindingResult(StrEnum):
    BOUND = "BOUND"
    UNAVAILABLE = "UNAVAILABLE"
    CONFLICT = "CONFLICT"


type InboundSessionBinding = Callable[
    [ConversationId, UUID], Awaitable[InboundSessionBindingResult]
]
"""Server-only association of an inbound channel session with an engine conversation."""


class Connector:
    """Base class of connector packages. `package` names the graph connector (`graph.connectors`)
    and the namespace of exported types and functions."""

    package: ClassVar[str]

    async def aclose(self) -> None:
        """Release the connector's resources (HTTP clients); bootstrap calls it on shutdown."""
        return

    def connection_description(self) -> ConnectorDescription:
        """How the Connections page shows this connector; override to report the
        environment, endpoint origin and whether credentials are configured. Never a secret."""
        return ConnectorDescription(title=self.package)

    def greeting_identity_operation(self) -> str | None:
        """Name of the configured server-only, real-time read for verified greeting identity."""
        return None

    def inbound_session_binding(self) -> InboundSessionBinding | None:
        """The configured server-only binding of a trusted inbound session, if supported."""
        return None

    def traversal_notice_hook(self) -> TraversalNoticeHook | None:
        """What to tell when a traversal ends or is handed to a person, if this
        connector wants it; raising asks the worker to try again later."""
        return None

    def traversal_export_hook(self) -> TraversalExportHook | None:
        """Where to send every traversal that changed, on a schedule, if this
        connector wants them; raising asks the worker to send the page again later."""
        return None

    def chat_signals_hook(self) -> ChatSignalsHook | None:
        """Where to send, within seconds, the moods messages showed and the guardrail
        hits, if this connector wants them; raising asks the worker to send
        them again later."""
        return None

    def guardrail_rules_source(self) -> GuardrailRulesSource | None:
        """Where the live guardrail rules come from, if this connector has them;
        raising keeps the rules in force."""
        return None

    def bound_health_check(self) -> BoundHealthCheck | None:
        """The connector's `@health_check` method, bound; None when it declares none."""
        found: list[BoundHealthCheck] = []
        for attribute in sorted(dir(type(self))):
            spec = getattr(getattr(type(self), attribute), _HEALTH_ATTRIBUTE, None)
            if isinstance(spec, HealthCheckSpec):
                found.append(BoundHealthCheck(spec=spec, handler=getattr(self, attribute)))
        if len(found) > 1:
            raise TypeError(f"{type(self).__name__} declares more than one health check")
        return found[0] if found else None

    @classmethod
    def operation_specs(cls) -> tuple[OperationSpec, ...]:
        specs: dict[str, OperationSpec] = {}
        for attribute in dir(cls):
            spec = getattr(getattr(cls, attribute), _SPEC_ATTRIBUTE, None)
            if isinstance(spec, OperationSpec):
                specs[spec.name] = spec
        return tuple(specs[name] for name in sorted(specs))

    def operations(self) -> tuple[BoundOperation, ...]:
        bound: list[BoundOperation] = []
        for attribute in dir(type(self)):
            spec = getattr(getattr(type(self), attribute), _SPEC_ATTRIBUTE, None)
            if not isinstance(spec, OperationSpec):
                continue
            reconciler = getattr(self, spec.reconcile) if spec.reconcile else None
            bound.append(
                BoundOperation(
                    spec=spec,
                    package=self.package,
                    handler=getattr(self, attribute),
                    reconciler=reconciler,
                )
            )
        return tuple(sorted(bound, key=lambda b: b.spec.name))
