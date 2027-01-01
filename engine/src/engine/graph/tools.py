"""What the validator needs to know about tools (V007, V008, V014): the `ToolCatalog` port.

The tool gateway owns the real operations; it exposes their signatures through this
port. `OpClass` and `Readiness` are defined here once and reused by the connector SDK.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from engine.graph.types import FieldDef, NamedType, PrimitiveType, TypeRef

BUILTIN_PACKAGE = "engine"
"""Package of the built-in tools (`engine.counter.*`, `engine.contact.*`): always available."""


class OpClass(StrEnum):
    READ = "READ"
    WRITE_IDEMPOTENT = "WRITE_IDEMPOTENT"
    WRITE_RECONCILABLE = "WRITE_RECONCILABLE"
    WRITE_UNSAFE = "WRITE_UNSAFE"

    @property
    def is_write(self) -> bool:
        return self is not OpClass.READ


class Readiness(StrEnum):
    READY = "READY"
    ASSUMED = "ASSUMED"
    """Built against an assumed contract (mock only); accepted in `local`, not beyond."""
    UNAVAILABLE = "UNAVAILABLE"


class TargetEnvironment(StrEnum):
    LOCAL = "local"
    UAT = "uat"
    PROD = "prod"

    def accepts(self, readiness: Readiness) -> bool:
        if readiness is Readiness.READY:
            return True
        return readiness is Readiness.ASSUMED and self is TargetEnvironment.LOCAL


@dataclass(frozen=True, slots=True)
class Callback:
    """Status updates a write starts: the provider later sends events on `source`
    (an event source, `config/event_sources.yaml`) carrying the value of the result's
    `reference` field (a dotted path, e.g. `ticket_no`). An `ACT` without `correlate`
    registers `(source, result.<reference>)` for its traversal after a confirmed write."""

    source: str
    reference: str

    def __post_init__(self) -> None:
        if not self.source.strip() or self.source != self.source.strip():
            raise ValueError("a callback names its event source (no surrounding spaces)")
        parts = self.reference.split(".")
        if not all(part.isidentifier() for part in parts):
            raise ValueError(f"callback reference {self.reference!r} is not a field path")

    @property
    def path(self) -> tuple[str, ...]:
        return tuple(self.reference.split("."))


@dataclass(frozen=True, slots=True)
class ToolSignature:
    """A tool as graphs see it: package, class, input fields, output type, readiness, and
    the business error codes it declares (empty = not declared).

    The rest is what the builder shows an author instead of engine names, all optional:
    `title` (the business action), `description`, `group` (the area of the system),
    `identity_inputs` (for a write: the inputs that make one call a different effect from
    another, the basis of a duplicate-prevention key; for a READ: the inputs that decide whose
    data it returns, which an `AGENT` must bind) and a plain label per business error
    code. Input labels and enum value labels are on the input `FieldDef`s.

    `callbacks` (writes only) are the status updates the write starts."""

    name: str
    package: str
    op_class: OpClass
    inputs: Mapping[str, FieldDef] = field(default_factory=dict)
    output: TypeRef | None = None
    readiness: Mapping[TargetEnvironment, Readiness] = field(default_factory=dict)
    business_errors: frozenset[str] = frozenset()
    title: str | None = None
    description: str | None = None
    group: str | None = None
    identity_inputs: tuple[str, ...] = ()
    business_error_labels: Mapping[str, str] = field(default_factory=dict)
    callbacks: tuple[Callback, ...] = ()

    def readiness_in(self, env: TargetEnvironment) -> Readiness:
        return self.readiness.get(env, Readiness.UNAVAILABLE)


class ToolCatalog(Protocol):
    def get(self, name: str) -> ToolSignature | None: ...


class InMemoryToolCatalog:
    """Tool signatures registered at bootstrap (filled from connector operations)."""

    def __init__(self, tools: Iterable[ToolSignature] = ()) -> None:
        self._tools: dict[str, ToolSignature] = {}
        for tool in tools:
            self.register(tool)

    def register(self, tool: ToolSignature) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool {tool.name} is already registered")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ToolSignature | None:
        return self._tools.get(name)

    def names(self) -> frozenset[str]:
        return frozenset(self._tools)


BUILTIN_GROUP_COUNTERS = "Counters"
BUILTIN_GROUP_CONTACTS = "Contacts"


def _input(name: str, kind: str, title: str, description: str) -> dict[str, FieldDef]:
    return {name: FieldDef(name, PrimitiveType(kind), title=title, description=description)}


def builtin_tools() -> tuple[ToolSignature, ...]:
    """Signatures of the built-in engine tools (graph-format §6.6); `connectors_builtin` implements
    them. The labels match the `connectors_builtin` declarations (a test compares them)."""
    counter = NamedType("engine", "Counter")
    ready = dict.fromkeys(TargetEnvironment, Readiness.READY)
    subject = {
        **_input(
            "namespace",
            "string",
            "What is counted",
            "A name for the kind of thing counted, e.g. failed_identifications.",
        ),
        **_input(
            "subject",
            "string",
            "Counted for",
            "Who or what the count belongs to, e.g. the customer or the conversation.",
        ),
    }
    counted = {
        **_input(
            "event_ref",
            "string",
            "Event reference",
            "A reference unique to the event being counted, so the same event counts once.",
        ),
        **_input(
            "window",
            "duration",
            "Counting period",
            "Only events within this period count (a rolling window, e.g. 24h).",
        ),
    }
    return (
        ToolSignature(
            "engine.counter.get",
            BUILTIN_PACKAGE,
            OpClass.READ,
            subject,
            counter,
            ready,
            title="Read a count",
            description="How many times something was counted in its period (0 if never).",
            group=BUILTIN_GROUP_COUNTERS,
            identity_inputs=("namespace", "subject"),
        ),
        ToolSignature(
            "engine.counter.increment",
            BUILTIN_PACKAGE,
            OpClass.WRITE_IDEMPOTENT,
            {**subject, **counted},
            counter,
            ready,
            title="Add one to a count",
            description="Counts an event once within the counting period and returns the "
            "new count.",
            group=BUILTIN_GROUP_COUNTERS,
            identity_inputs=("namespace", "subject", "event_ref"),
        ),
        ToolSignature(
            "engine.counter.reset",
            BUILTIN_PACKAGE,
            OpClass.WRITE_IDEMPOTENT,
            subject,
            counter,
            ready,
            title="Reset a count",
            description="Sets a count back to zero.",
            group=BUILTIN_GROUP_COUNTERS,
            identity_inputs=("namespace", "subject"),
        ),
        ToolSignature(
            "engine.contact.link_customer",
            BUILTIN_PACKAGE,
            OpClass.WRITE_IDEMPOTENT,
            {
                **_input(
                    "contact",
                    "string",
                    "Contact",
                    "The customer's contact on this channel (the conversation's contact id).",
                ),
                **_input(
                    "customer_ref",
                    "string",
                    "Customer reference",
                    "The account the customer confirmed, so next time they are recognised.",
                ),
            },
            None,
            ready,
            title="Remember who the customer is",
            description="Links the customer's contact to the account they confirmed.",
            group=BUILTIN_GROUP_CONTACTS,
            identity_inputs=("contact", "customer_ref"),
        ),
        ToolSignature(
            "engine.contact.set_phone",
            BUILTIN_PACKAGE,
            OpClass.WRITE_IDEMPOTENT,
            {
                **_input(
                    "mobile",
                    "string",
                    "Mobile number",
                    "The mobile number the customer gave; account lookups use it from now on.",
                ),
            },
            None,
            ready,
            title="Remember the customer's mobile number",
            description="Records the mobile number the customer gave in this conversation.",
            group=BUILTIN_GROUP_CONTACTS,
            identity_inputs=("mobile",),
        ),
    )
