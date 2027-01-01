"""The builder's outbound ports: the `ScenarioChecker` behind the publish gate and
the `PreviewWorlds` behind preview sessions.

The engine never imports the simulator (`.importlinter`, engine-generic): the checker is a
port here, implemented outside the engine (`simulator/checker.py`) and loaded from
`RE_BUILDER__SCENARIO_CHECKER` (`module:function`, a factory taking the engine `Settings`).

A check runs a draft's stored scenarios once each against an isolated world (never the live
store or live traversals) that holds the candidate and copies of the published graphs it needs.
Models are real Gemini; a checker never substitutes a fake model.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol, runtime_checkable
from uuid import UUID

from engine.application.builder.diagnosis import (
    Diagnosis,
    DiagnosisCategory,
    DiagnosisEvidence,
    DiagnosisStep,
    diagnose,
    summarize,
)
from engine.application.builder.findings import Finding
from engine.application.builder.results import RefusalCode
from engine.application.conversation_feed import Feed
from engine.application.traversal_report import TraversalReport
from engine.application.web_chat import TurnSent
from engine.domain.coverage import CoverageSummary
from engine.domain.graph_check import CheckRunStatus
from engine.domain.graph_record import GraphKindName, PublishedGraph
from engine.domain.traversal import TraversalId
from engine.domain.values import JsonValue
from engine.graph.diagnostics import Diagnostic

FINAL_STATUSES = (CheckRunStatus.PASSED, CheckRunStatus.FAILED, CheckRunStatus.ERROR)


class ScenarioStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    """An expectation did not hold, or the world refused an action."""
    ERROR = "ERROR"
    """The world broke (harness or engine fault), or a model was needed without a key."""
    DEFERRED = "DEFERRED"
    """The scenario uses an entry the checker cannot run yet; it does not pass."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckCandidate:
    """The draft content one check run tests: exactly what `candidate_checksum` covers."""

    graph_id: str
    kind: GraphKindName
    base_version: int | None
    """The published version the draft started from, if any."""
    install_version: int
    """The version the candidate is installed as in the check world (the stand-in rule,
    `install_version_for`): the next version for a root graph, the base version for a
    subgraph, so callers that pin `id@base` run the candidate."""
    spec: Mapping[str, JsonValue]
    """The raw draft document as saved; its `graph.version` is replaced by
    `install_version` in the check world."""
    scenarios: tuple[JsonValue, ...]
    fixtures: Mapping[str, "InlineFixture"] = field(default_factory=dict)
    follow_path: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class InlineFixture:
    base: str | None
    data: Mapping[str, JsonValue]

    def to_json(self) -> dict[str, JsonValue]:
        return {"base": self.base, "data": dict(self.data)}


@dataclass(frozen=True, slots=True, kw_only=True)
class TranscriptEntry:
    """One line of a scenario run's transcript: what the customer or the world did
    (`user`, `contact`, `event`, `advance`, `fault`, `crash`), what the bot said (`reply`),
    the nodes visited (`visits`, with `nodes` as frame paths), a check (`expect`,
    `assert`), or a `note`."""

    kind: str
    text: str
    entry: int | None = None
    """The script entry (0-based) that produced the line; None for the start and `assert`."""
    nodes: tuple[str, ...] = ()
    edges: tuple[str, ...] = ()

    def to_json(self) -> dict[str, JsonValue]:
        return {
            "kind": self.kind,
            "text": self.text,
            "entry": self.entry,
            "nodes": list(self.nodes),
            "edges": list(self.edges),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class ScenarioReport:
    scenario_id: str
    title: str
    status: ScenarioStatus
    failures: tuple[str, ...] = ()
    model_calls: int = 0
    model_blocked: bool = False
    """A model call was needed but `GOOGLE_API_KEY` is not set."""
    duration_s: float = 0.0
    transcript: tuple[TranscriptEntry, ...] = ()
    """What happened, line by line."""
    failure: str | None = None
    """The first failure as one plain sentence; None when the scenario passed."""
    failure_entry: int | None = None
    """The script entry (0-based) that failed; None for the start or the final `assert`."""
    failure_node: str | None = None
    """The frame path of the node the conversation was at when it failed
    (`identify_account/confirm_one`; a root node is its id)."""
    edges_taken: tuple[str, ...] = ()
    findings: tuple[Finding, ...] = ()
    diagnosis: Diagnosis | None = None

    @property
    def explanation(self) -> Diagnosis | None:
        if self.status is ScenarioStatus.PASSED:
            return None
        if self.diagnosis is not None:
            return self.diagnosis
        category = (
            DiagnosisCategory.NEEDS_MODEL
            if self.model_blocked
            else DiagnosisCategory.HARNESS_ERROR
            if self.status is ScenarioStatus.ERROR
            else DiagnosisCategory.ACTION_REFUSED
        )
        return diagnose(
            category,
            subject=self.title or self.scenario_id,
            step=DiagnosisStep(index=self.failure_entry, node=self.failure_node),
            evidence=DiagnosisEvidence(
                detail=self.failure or next(iter(self.failures), None),
                transcript_tail=tuple(line.text for line in self.transcript[-8:]),
            ),
        )

    @property
    def failure_node_id(self) -> str | None:
        """The node id of `failure_node` (in the deepest frame's graph)."""
        return self.failure_node.rpartition("/")[2] if self.failure_node else None

    def to_json(self) -> dict[str, JsonValue]:
        diagnosis = self.explanation
        return {
            "id": self.scenario_id,
            "title": self.title,
            "status": self.status.value,
            "failures": list(self.failures),
            "model_calls": self.model_calls,
            "model_blocked": self.model_blocked,
            "duration_s": round(self.duration_s, 3),
            "failure": self.failure,
            "failure_entry": self.failure_entry,
            "failure_node": self.failure_node,
            "failure_node_id": self.failure_node_id,
            "transcript": [line.to_json() for line in self.transcript],
            "edges_taken": list(self.edges_taken),
            "diagnosis": diagnosis.model_dump(mode="json") if diagnosis is not None else None,
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class CheckReport:
    """The outcome of one check, stored as JSON in `graph_check_run.report`."""

    status: CheckRunStatus
    """PASSED (every scenario passed), FAILED (a scenario failed or was deferred), or ERROR
    (the check could not run to a verdict)."""
    scenarios: tuple[ScenarioReport, ...] = ()
    error: str | None = None
    """Why the check could not run (ERROR only)."""
    installed_as: str | None = None
    """`id@version` the candidate ran as in the check world."""
    duration_s: float = 0.0
    notes: tuple[str, ...] = field(default_factory=tuple)
    coverage: CoverageSummary | None = None
    findings: tuple[Finding, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in FINAL_STATUSES:
            raise ValueError(f"a check report is final; got {self.status}")

    @classmethod
    def failure(cls, message: str, *, installed_as: str | None = None) -> "CheckReport":
        """An ERROR report: the check could not reach a verdict."""
        return cls(status=CheckRunStatus.ERROR, error=message, installed_as=installed_as)

    @classmethod
    def of(
        cls,
        scenarios: Sequence[ScenarioReport],
        *,
        installed_as: str | None = None,
        duration_s: float = 0.0,
        notes: Sequence[str] = (),
    ) -> "CheckReport":
        """The verdict over scenario results: any ERROR → ERROR; any FAILED or DEFERRED →
        FAILED; all PASSED → PASSED. No scenarios → ERROR (a check needs at least one)."""
        statuses = {s.status for s in scenarios}
        error: str | None = None
        if not scenarios:
            status, error = CheckRunStatus.ERROR, "no scenarios ran"
        elif ScenarioStatus.ERROR in statuses:
            status = CheckRunStatus.ERROR
            error = "a scenario could not run to a verdict (see its failures)"
        elif statuses == {ScenarioStatus.PASSED}:
            status = CheckRunStatus.PASSED
        else:
            status = CheckRunStatus.FAILED
        return cls(
            status=status,
            scenarios=tuple(scenarios),
            error=error,
            installed_as=installed_as,
            duration_s=duration_s,
            notes=tuple(notes),
        )

    def to_json(self) -> dict[str, JsonValue]:
        counts: dict[str, JsonValue] = {
            status.value: sum(1 for s in self.scenarios if s.status is status)
            for status in ScenarioStatus
        }
        diagnoses = [explanation for item in self.scenarios if (explanation := item.explanation)]
        diagnoses.extend(finding.explanation for finding in self.findings)
        return {
            "status": self.status.value,
            "error": self.error,
            "installed_as": self.installed_as,
            "duration_s": round(self.duration_s, 3),
            "counts": counts,
            "scenarios": [s.to_json() for s in self.scenarios],
            "notes": list(self.notes),
            "coverage": self.coverage.to_json() if self.coverage is not None else None,
            "findings": [finding.to_json() for finding in self.findings],
            "diagnosis_summary": summarize(diagnoses).model_dump(mode="json"),
        }


class ScenarioChecker(Protocol):
    """Checks a draft's scenarios. Implemented outside the engine."""

    def validate(self, scenarios: Sequence[JsonValue]) -> list[Diagnostic]:
        """Syntax problems of `scenarios` (the `tests.yaml` rules, graph-format §12), with
        YAML paths rooted at `scenarios[i]`. Empty: they can be run."""
        ...

    async def run(
        self,
        candidate: CheckCandidate,
        dependencies: Sequence[PublishedGraph],
        *,
        active: Mapping[str, int],
    ) -> CheckReport:
        """Run every scenario of `candidate` once in an isolated world holding `candidate`
        (as `candidate.install_version`, active when it is a root graph) and `dependencies`,
        with `active` naming the active version of each other root graph. Never raises for a
        failed or broken check: that is a FAILED or ERROR report."""
        ...


@runtime_checkable
class ScenarioEventSupport(Protocol):
    def supported_event_statuses(self) -> Mapping[str, Sequence[str]]: ...


# --- preview sessions -------------------------------------------------------


RESERVED_MESSAGE_PREFIX = "preview:"
"""Message ids a world sends itself (the `start` choice) begin with this; the API refuses
it on a client's `message_id`, so the two never collide as duplicates."""


@dataclass(frozen=True, slots=True, kw_only=True)
class WorldSpec:
    """Everything one memory test world is built from. The engine validates it from
    the live store (read-only); the adapter only stores it in the world's own store.

    `fixture`, `user_key` and the `start` intent are opaque strings to the engine: only the
    adapter knows what they mean for a tenant's systems. Connected adapters
    refuse mock fixture fields and select backend endpoints only from server settings."""

    preview_id: str
    rows: tuple[PublishedGraph, ...]
    """Every graph of the world, stored PUBLISHED there (a RETIRED target is copied as
    PUBLISHED; the live row is untouched)."""
    active: Mapping[str, int]
    """The world's active pointers: graph id → version."""
    installed_as: str
    """`id@version` the target runs as in the world."""
    channel: str
    start_at: datetime
    """Mock previews start their frozen clock here; connected tests use real time."""
    fixture: str | None = None
    inline_fixture: InlineFixture | None = None
    user_key: str | None = None
    """The customer's channel key; None: the adapter picks the fixture's first customer."""
    start_intent: str | None = None
    """Send the menu choice for this intent once the conversation is open (or, if the menu
    does not offer it, the intent's first example text)."""


@dataclass(frozen=True, slots=True)
class WorldRefused:
    """The adapter could not build the world, or the mock refused an action."""

    reason: str
    code: RefusalCode = RefusalCode.NOT_PREVIEWABLE


@dataclass(frozen=True, slots=True, kw_only=True)
class FixtureOption:
    id: str
    title: str
    summary: str | None = None
    """One plain sentence about the test customer."""
    intents: tuple[str, ...] = ()
    """Root intents the fixture is meant to start (opaque to the engine)."""
    tools: tuple[str, ...] = ()
    """Operations the fixture has data for (the builder offers it for graphs using them)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CustomerOption:
    fixture: str
    user_key: str
    label: str
    summary: str | None = None
    """Its fixture's summary."""


@dataclass(frozen=True, slots=True, kw_only=True)
class EventSourceOption:
    name: str
    statuses: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class FailedVisit:
    """A traversal of a preview world that ended FAILED, and the visit where it failed (the
    runtime's reason as recorded on that visit). `node_id` is the failing node of the frame
    the traversal was in (`graph`: `id@version` of that frame's graph)."""

    traversal_id: UUID
    graph: str
    node_id: str
    node_type: str
    reason: str
    """The runtime's reason, as recorded (developer wording; the builder rewords it)."""
    at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewOptions:
    """What an author can choose when starting and driving a preview world."""

    channels: tuple[str, ...]
    supported_tools: tuple[str, ...] = ()
    fixtures: tuple[FixtureOption, ...] = ()
    customers: tuple[CustomerOption, ...] = ()
    event_sources: tuple[EventSourceOption, ...] = ()


class TestChatWorld(Protocol):
    """One memory-backed interactive world. Every action settles before it returns:
    due timers, signals, recovery and the outbox run until it is quiet, so no background
    worker is involved. The caller serializes actions on one world (one writer)."""

    @property
    def clock_at(self) -> datetime:
        """The world's clock (frozen for ordinary previews)."""
        ...

    @property
    def user_key(self) -> str:
        """The customer's channel key the world talks as."""
        ...

    @property
    def model_calls(self) -> int:
        """Model calls the world has made so far (real Gemini)."""
        ...

    async def start(self) -> Feed | WorldRefused:
        """Open the conversation and, with a `start_intent`, send its menu choice; the feed
        of the conversation so far."""
        ...

    async def open_conversation(self, *, new: bool) -> Feed:
        """`StartConversation` in the world; `new` closes the open conversation first."""
        ...

    async def send(
        self, *, message_id: str, text: str | None, button: str | None, after: UUID | None
    ) -> TurnSent:
        """`HandleTurn` for one customer message; a repeated `message_id` is a duplicate. The feed
        after `after`."""
        ...

    async def messages(self, *, after: UUID | None) -> Feed:
        """The open conversation's feed after `after`."""
        ...

    async def traversal_report(self, traversal_id: TraversalId) -> TraversalReport | None:
        """A traversal of this world, with its visits, tool calls, decisions, model calls."""
        ...

    async def failures(self) -> tuple[FailedVisit, ...]:
        """Every traversal of the world that ended FAILED so far, in the order they ended
        (the builder says why a preview stopped)."""
        ...

    async def aclose(self) -> None:
        """Release the world's store, engine, mock and clients."""
        ...


class PreviewWorld(TestChatWorld, Protocol):
    """A mock-only preview world, with simulated event and time controls."""

    async def post_event(
        self, *, source: str, key: str | None, status: str, after: UUID | None
    ) -> Feed | WorldRefused: ...

    async def advance(self, by: timedelta, *, after: UUID | None) -> Feed: ...


class PreviewWorlds(Protocol):
    """Builds preview worlds. Implemented outside the engine
    (`simulator.preview:create`, loaded from `RE_BUILDER__PREVIEW_WORLDS`). A world holds
    only its adapter's mock connectors and the built-in engine connector, never a configured
    live connector."""

    async def options(self) -> PreviewOptions: ...

    async def open(self, spec: WorldSpec) -> PreviewWorld | WorldRefused:
        """Build and settle the world `spec` describes; never raises for a world that does
        not load (that is a `WorldRefused`)."""
        ...


class ConnectedTestWorlds(Protocol):
    """Explicit opt-in backend tests, separate from mock-only PreviewWorlds.

    Graph/runtime state stays in memory; configured backend operations may have real effects.
    Endpoints and credentials are selected by server configuration, never WorldSpec.
    """

    async def options(self) -> PreviewOptions: ...

    async def open(self, spec: WorldSpec) -> TestChatWorld | WorldRefused: ...
