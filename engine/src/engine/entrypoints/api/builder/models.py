"""Request and response bodies of the builder API (`/v1/builder`).

Responses are read from the services' values (`from_attributes`), so a field renamed in the
application layer fails here, at the boundary, not in a client. Graph documents, layouts,
scenarios, JSON Schemas and reports are JSON objects by nature and typed as such.
"""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from engine.application.builder.diagnosis import Diagnosis, DiagnosisSummary
from engine.application.builder.findings import FindingKind
from engine.application.builder.ports import ScenarioStatus, TranscriptEntry
from engine.domain.coverage import ConstraintValue, CoverageCriterion, EdgeDriver
from engine.domain.graph_check import CheckRunKind, CheckRunStatus
from engine.domain.graph_event import GraphEventKind
from engine.domain.graph_record import GraphKindName, GraphStatus
from engine.domain.graph_test_suggestion import SuggestionStatus
from engine.domain.inbox import EventKind
from engine.domain.test_fixture import FixtureOrigin
from engine.entrypoints.api.problems import DiagnosticOut
from engine.graph.analysis.paths import DEFAULT_MAX_PATHS, MAX_LOOP_UNROLL, MAX_PATHS
from engine.graph.tools import OpClass, Readiness, TargetEnvironment

type JsonObject = dict[str, JsonValue]

GRAPH_ID = Field(min_length=1, max_length=128)
MAX_EXPRESSION_CHARS = 8_192
MAX_TEMPLATE_CHARS = 20_000
MAX_LOCAL_NAME_CHARS = 64


class _Request(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class _View(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)


class PathsQuery(_Request):
    criterion: CoverageCriterion = CoverageCriterion.EDGES
    k: int = Field(default=1, ge=0, le=MAX_LOOP_UNROLL)
    max_paths: int = Field(default=DEFAULT_MAX_PATHS, ge=1, le=MAX_PATHS)


class EdgeRefOut(_View):
    id: str
    source: str
    target: str
    label: str


class GenerateRequest(_Request):
    criterion: CoverageCriterion = CoverageCriterion.EDGES
    k: Annotated[int, Field(ge=0, le=MAX_LOOP_UNROLL)] = 1
    max_paths: Annotated[int, Field(ge=1, le=MAX_PATHS)] = DEFAULT_MAX_PATHS
    use_model: bool | None = None


class SaveFixtureRequest(_Request):
    base: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    data: JsonObject
    covers: list[str] = Field(default_factory=list)


class CreateFixtureRequest(SaveFixtureRequest):
    id: Annotated[str, Field(min_length=1, max_length=128)]


class DescribeFixtureRequest(_Request):
    description: Annotated[str, Field(min_length=1, max_length=8_192)]
    base: Annotated[str, Field(min_length=1, max_length=128)] | None = None


class FixtureOut(_View):
    id: str
    base: str | None
    data: JsonObject
    covers: list[str]
    origin: FixtureOrigin
    created_by: str
    revision: int


class FixturePage(BaseModel):
    items: list[FixtureOut]
    next_cursor: str | None = None


class SuggestionOut(_View):
    id: UUID
    graph_id: str
    draft_revision: int
    path_id: str
    criterion: CoverageCriterion
    scenario: JsonObject
    fixture_ref: str | None
    status: SuggestionStatus
    reason: str | None
    needs_model: bool
    diagnosis: Diagnosis | None = None


class ConstraintOut(_View):
    path: str
    operator: str
    value: ConstraintValue
    writer_node: str | None
    tool: str | None
    field: str | None


class PathStepOut(_View):
    edge: EdgeRefOut
    driver: EdgeDriver
    constraints: list[ConstraintOut]
    button: str | None
    source: str | None
    duration: str | int | None
    tool: str | None


class PathOut(_View):
    id: str
    criterion: CoverageCriterion
    steps: list[PathStepOut]
    nodes: list[str]
    outcome: str | None
    intent: str | None


class CoverageOut(_View):
    covered_edges: int
    total_edges: int
    covered_nodes: int
    total_nodes: int
    uncovered_edges: list[str]
    uncovered_nodes: list[str]


# --- catalog ---------------------------------------------------------------------------------


class NodeTypeOut(_View):
    type: str
    group: str
    traits: list[str]
    required_edges: list[str]
    optional_edges: list[str]
    optional_edge_prefixes: list[str]
    any_label: bool
    common_edges: list[str]
    runnable: bool


class FieldOut(_View):
    name: str
    type: str
    required: bool
    title: str | None = Field(default=None, description="The plain label to show instead of `name`")
    description: str | None = Field(default=None, description="Help text for the field")
    enum_labels: dict[str, str] = Field(
        default_factory=dict,
        description="A plain label per value of an enum field (or a list of enum values)",
    )


class CallbackOut(_View):
    source: str = Field(description="The event source the status updates arrive on")
    reference: str = Field(description="The result field the updates carry")
    title: str | None = Field(default=None, description="The source's plain name")


class ToolOut(_View):
    name: str
    package: str
    op_class: OpClass
    inputs: list[FieldOut]
    output: str | None
    readiness: dict[TargetEnvironment, Readiness]
    business_errors: list[str] = Field(
        default_factory=list,
        description="Codes a FETCH may route on as `business_error.<CODE>`; "
        "empty: the operation declares none",
    )
    title: str | None = Field(default=None, description="The business action in plain words")
    description: str | None = None
    group: str | None = Field(
        default=None, description="The area of the system it belongs to, e.g. Complaints"
    )
    identity_inputs: list[str] = Field(
        default_factory=list,
        description="Reads: the inputs that decide whose data is returned; an AGENT must bind "
        "each of them. Writes: the inputs that make one call a different effect from another "
        "(the basis of a duplicate-prevention key)",
    )
    business_error_labels: dict[str, str] = Field(
        default_factory=dict, description="A plain sentence per business error code"
    )
    callbacks: list[CallbackOut] = Field(
        default_factory=list,
        description="Writes: the status updates the write starts; an ACT of this "
        "tool without `correlate` links them by itself",
    )


class NamedTypeOut(_View):
    name: str
    namespace: str
    fields: list[FieldOut]


class FunctionOut(_View):
    name: str
    arity: int
    namespace: str | None
    may_return_unknown: bool
    doc: str


class SubgraphOut(_View):
    ref: str
    graph_id: str
    version: int
    title: str
    description: str | None
    inputs: list[FieldOut]
    outputs: list[FieldOut]
    outcomes: list[str]


class TeamOut(_View):
    name: str = Field(description="The queue id a HANDOFF stores in `queue`")
    title: str = Field(description="The team's plain name")
    reasons: list[str] = Field(
        default_factory=list, description="Plain reasons usually given when handing over to it"
    )


class EventStatusOut(_View):
    value: str
    label: str | None


class EventSourceOut(_View):
    name: str
    kind: EventKind
    correlation_source: str
    payload_model: str | None
    payload_fields: list[str]
    title: str | None = Field(default=None, description="The source's plain name")
    payload_type: str | None = Field(
        default=None,
        description="The graph type of the body (`<namespace>.<Model>`): the type of a "
        "WAIT_EVENT's saved value",
    )
    status_field: str | None = None
    statuses: list[EventStatusOut] = Field(
        default_factory=list,
        description="Values of the status field, in declared order, with plain labels",
    )


class EnumsOut(_View):
    fact_sources: list[str]
    freshness_classes: list[str]
    target_environments: list[str]
    graph_kinds: list[str]
    op_classes: list[str]


# --- graphs ----------------------------------------------------------------------------------


class VersionSummaryOut(_View):
    version: int
    status: GraphStatus
    published_at: datetime
    published_by: str
    note: str | None = None
    """The publisher's change note, if one was given."""


class GraphOverviewOut(_View):
    graph_id: str
    kind: GraphKindName
    title: str
    versions: list[VersionSummaryOut]
    active: int | None
    draft_revision: int | None


class GraphVersionOut(_View):
    graph_id: str
    version: int
    kind: GraphKindName
    status: GraphStatus
    checksum: str
    spec: JsonObject
    layout: JsonObject | None
    scenarios: list[JsonValue]
    published_at: datetime
    published_by: str
    retired_at: datetime | None
    retired_by: str | None
    note: str | None = None
    """The publisher's change note, if one was given."""


class UsageOut(_View):
    ref: str
    kind: GraphKindName
    status: GraphStatus
    is_active: bool
    open_traversals: int


class CallerOut(_View):
    """A stored version that pins the subgraph version, and the nodes that do."""

    ref: str
    graph_id: str
    version: int
    status: GraphStatus
    is_active: bool
    nodes: list[str]


class DraftCallerOut(_View):
    graph_id: str
    revision: int
    nodes: list[str]


class CallersOut(_View):
    """Who pins a subgraph version: stored versions and drafts."""

    ref: str
    callers: list[CallerOut]
    drafts: list[DraftCallerOut]


class ActivateRequest(_Request):
    version: int = Field(ge=1)


class RetireRequest(_Request):
    """Retiring cannot be undone: the body must say so (and makes the request a JSON one)."""

    confirm: Literal[True]


class ActivatedOut(_View):
    ref: str
    previous: int | None
    changed: bool
    """False when the version was already active (nothing written)."""


class DeactivatedOut(_View):
    graph_id: str
    previous: int | None
    """The version that was active; null when the graph was already offline."""
    changed: bool
    """False when the graph had no active version (nothing written)."""
    open_traversals: int
    """Open traversals pinned to `previous`; they keep running on it."""
    notes: list[str]


class RetiredOut(_View):
    ref: str
    open_traversals: int
    """Open traversals still pinned to the version; they finish on it."""


class EventOut(_View):
    event_id: UUID
    graph_id: str
    version: int | None
    kind: GraphEventKind
    actor: str
    at: datetime
    details: JsonObject


class EventPage(BaseModel):
    items: list[EventOut]
    next_cursor: str | None
    """Pass as `cursor` for the next page; None on the last page."""


# --- drafts ----------------------------------------------------------------------------------


class CreateDraftRequest(_Request):
    graph_id: str = GRAPH_ID
    kind: GraphKindName
    from_version: int | None = Field(default=None, ge=1)
    """Copy this published version (spec, layout, scenarios); omitted: a skeleton."""


class SaveDraftRequest(_Request):
    spec: JsonObject
    """The graph document as the canvas holds it; it may be invalid."""
    layout: JsonObject | None = None
    scenarios: list[JsonValue] = Field(default_factory=list)


class DraftOut(_View):
    graph_id: str
    kind: GraphKindName
    revision: int
    """Send it back as `If-Match` (also the `ETag` header) to save or delete."""
    base_version: int | None
    spec: JsonObject
    layout: JsonObject | None
    scenarios: list[JsonValue]
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str


class DraftSummaryOut(_View):
    graph_id: str
    kind: GraphKindName
    revision: int
    base_version: int | None
    updated_at: datetime
    updated_by: str


class DraftPage(BaseModel):
    items: list[DraftSummaryOut]
    next_cursor: str | None


class DraftDeletedOut(_View):
    graph_id: str
    revision: int


# --- validation ------------------------------------------------------------------------------


class ValidateDraftRequest(_Request):
    """Empty for now (`{}`): a mutation-class POST always carries a JSON body."""


class ValidateDocumentRequest(_Request):
    document: JsonObject


class ValidationOut(BaseModel):
    target: TargetEnvironment
    candidate: str | None
    """The `id@version` the document was judged as (its next version)."""
    valid: bool
    diagnostics: list[DiagnosticOut]


class _FieldCheckRequest(_Request):
    graph_id: str | None = Field(default=None, min_length=1, max_length=128)
    """Judge in the scope of this graph id's stored draft."""
    document: JsonObject | None = None
    """Or in the scope of an unsaved document (at most one of the two)."""
    local_names: list[Annotated[str, Field(min_length=1, max_length=MAX_LOCAL_NAME_CHARS)]] = Field(
        default_factory=list, max_length=32
    )
    """Node-local names in scope, e.g. `value`, `item`, `result`."""
    yaml_path: str = Field(default="<field>", max_length=512)

    @model_validator(mode="after")
    def _one_scope(self) -> Self:
        if self.graph_id is not None and self.document is not None:
            raise ValueError("send `graph_id` or `document`, not both")
        return self


class ExpressionCheckRequest(_FieldCheckRequest):
    source: Annotated[str, Field(max_length=MAX_EXPRESSION_CHARS)] | bool | int | float
    """A CEL expression (or a literal, as a guard or value may be)."""


class TemplateCheckRequest(_FieldCheckRequest):
    text: str = Field(max_length=MAX_TEMPLATE_CHARS)


class ScenarioCheckRequest(_Request):
    scenarios: list[JsonValue]


class FieldCheckOut(BaseModel):
    valid: bool
    diagnostics: list[DiagnosticOut]


# --- checks and publish ----------------------------------------------------------------------


class ScenarioReportOut(_View):
    model_config = ConfigDict(extra="allow")

    id: str
    title: str | None = None
    status: ScenarioStatus
    failures: list[str] = Field(default_factory=list)
    model_calls: int = 0
    model_blocked: bool = False
    duration_s: float = 0.0
    transcript: list[TranscriptEntry] = Field(default_factory=list)
    failure: str | None = None
    failure_entry: int | None = None
    failure_node: str | None = None
    failure_node_id: str | None = None
    edges_taken: list[str] = Field(default_factory=list)
    diagnosis: Diagnosis | None = None


class FindingOut(_View):
    kind: FindingKind
    node: str | None
    path_id: str | None
    message: str
    diagnosis: Diagnosis | None = None


class CheckReportOut(_View):
    model_config = ConfigDict(extra="allow")

    status: CheckRunStatus | None = None
    error: str | None = None
    installed_as: str | None = None
    duration_s: float = 0.0
    counts: dict[ScenarioStatus, int] = Field(default_factory=dict)
    scenarios: list[ScenarioReportOut] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    coverage: CoverageOut | None = None
    findings: list[FindingOut] = Field(default_factory=list)
    diagnosis_summary: DiagnosisSummary | None = None


class CheckRunOut(_View):
    check_id: UUID
    graph_id: str
    draft_revision: int | None
    """The draft revision checked; None for a run of a published version."""
    graph_version: int | None = None
    """The published version whose tests ran; None for a draft run."""
    candidate_checksum: str
    status: CheckRunStatus
    kind: CheckRunKind
    suggestion_ids: tuple[UUID, ...]
    scenario_ids: tuple[str, ...]
    requested_at: datetime
    requested_by: str
    started_at: datetime | None
    finished_at: datetime | None
    attempts: int
    report: CheckReportOut | None
    """Per scenario: status, failures, model use; None until finished."""


class CheckRequest(_Request):
    kind: CheckRunKind = CheckRunKind.GATE
    suggestion_ids: list[UUID] = Field(default_factory=list, max_length=MAX_PATHS)
    scenario_ids: list[str] | None = None

    @model_validator(mode="after")
    def selected_suggestions(self) -> "CheckRequest":
        if bool(self.suggestion_ids) != (self.kind is CheckRunKind.EXPLORE):
            raise ValueError("supply suggestion_ids only for EXPLORE checks")
        if len(set(self.suggestion_ids)) != len(self.suggestion_ids):
            raise ValueError("suggestion_ids must be distinct")
        if self.scenario_ids is not None and self.kind is not CheckRunKind.GATE:
            raise ValueError("supply scenario_ids only for GATE checks")
        return self


class PublishRequest(_Request):
    revision: int = Field(ge=1)
    """The draft revision the gate judges (its check must have PASSED on it)."""
    env: TargetEnvironment | None = None
    """Validation target; omitted: the process's `RE_TOOLS__TARGET`."""
    activate: bool = False
    note: str | None = Field(default=None, min_length=1, max_length=500)
    """Optional change note, 1 to 500 characters (surrounding whitespace is stripped first, so a
    blank note is refused). Stored with the version (`note` in the version list and detail)
    and in the `PUBLISHED` event's details."""

    @field_validator("note", mode="before")
    @classmethod
    def _strip_note(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class PublishedOut(BaseModel):
    ref: str
    version: int
    checksum: str
    activated: bool
    previous_active: int | None
    warnings: list[DiagnosticOut]


# --- connections -------------------------------------------------------------------


class ConnectionOperationOut(_View):
    name: str
    op_class: OpClass
    inputs: list[FieldOut]
    output: str | None
    readiness: dict[TargetEnvironment, Readiness]
    ready_here: bool
    freshness: str
    timeout_s: float
    error_codes: list[str]


class ConnectionVersionUseOut(_View):
    ref: str
    graph_id: str
    version: int
    status: GraphStatus
    is_active: bool
    declared: bool
    nodes: list[str]


class ConnectionDraftUseOut(_View):
    graph_id: str
    revision: int
    declared: bool
    nodes: list[str]


class ConnectionOut(_View):
    """One installed connector. Never a secret: `endpoint` is `scheme://host[:port]` and
    credentials are a boolean (None: the connector uses none)."""

    id: str
    title: str
    module: str
    environment: str | None
    endpoint: str | None
    credentials_configured: bool | None
    health_check: str | None
    operations: list[ConnectionOperationOut]
    types: list[str]
    extension_hooks: list[str]
    versions: list[ConnectionVersionUseOut]
    drafts: list[ConnectionDraftUseOut]


class ConnectionsOut(_View):
    target: TargetEnvironment
    connectors: list[ConnectionOut]
    extension_hooks: list[str]


class ProbeRequest(_Request):
    """Empty (`{}`): a mutation-class POST always carries a JSON body."""


class ProbeOut(_View):
    id: str
    status: Literal["reachable", "unreachable", "not_supported"]
    reachable: bool | None
    latency_ms: int | None
    error_class: str | None
    check: str | None
    checked_at: datetime
