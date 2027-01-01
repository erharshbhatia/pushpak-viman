"""Results of scenario runs, aggregated over `repeat` runs and over a suite.

A scenario passes only when every one of its runs passes: the usual exit criterion is three
passing runs in a row (a scenario that flips is a defect).
"""

from dataclasses import dataclass
from enum import StrEnum

from engine.application.builder.diagnosis import Diagnosis
from engine.application.builder.findings import Finding
from engine.graph.positions import Location
from simulator.assertions import Mismatch
from simulator.transcript import Transcript


class RunStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    """A check did not hold, or the world refused an action."""
    ERROR = "ERROR"
    """The harness raised (a bug in the simulator or the engine)."""
    DEFERRED = "DEFERRED"
    """The scenario uses an entry this build does not run yet (`crash`)."""


@dataclass(frozen=True, slots=True)
class Failure:
    """Why a run did not pass, and which part of `tests.yaml` it points at."""

    message: str
    entry_index: int | None = None
    """Script entry index; `None` for the scenario start and for `assert`."""
    location: Location | None = None
    entry_kind: str | None = None
    """`user`, `event`, `expect`, … or `assert`; None for the scenario start or a harness
    error."""
    checks: tuple[Mismatch, ...] = ()
    """The checks that did not hold (`expect` and `assert` failures)."""
    node: str | None = None
    diagnosis: Diagnosis | None = None
    """The frame path of the current traversal's node when the run stopped."""
    fixture_refused: bool = False
    detail: str | None = None

    def where(self) -> str:
        if self.location is None:
            return "<tests.yaml>"
        return f"{self.location.file}:{self.location.line}"


@dataclass(frozen=True, slots=True)
class ScenarioRun:
    scenario_id: str
    attempt: int
    """1-based run number within the repeat loop."""
    status: RunStatus
    failures: tuple[Failure, ...]
    transcript: Transcript
    findings: tuple[Finding, ...] = ()
    tool_failure: Diagnosis | None = None

    @property
    def edges_taken(self) -> tuple[str, ...]:
        return tuple(edge for line in self.transcript.lines for edge in line.edges)


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    scenario_id: str
    title: str
    runs: tuple[ScenarioRun, ...]

    @property
    def passed_runs(self) -> int:
        return sum(1 for run in self.runs if run.status is RunStatus.PASSED)

    @property
    def status(self) -> RunStatus:
        statuses = {run.status for run in self.runs}
        if statuses == {RunStatus.PASSED}:
            return RunStatus.PASSED
        if RunStatus.ERROR in statuses:
            return RunStatus.ERROR
        if RunStatus.FAILED in statuses:
            return RunStatus.FAILED
        return RunStatus.DEFERRED

    @property
    def first_unpassed(self) -> ScenarioRun | None:
        return next((run for run in self.runs if run.status is not RunStatus.PASSED), None)


@dataclass(frozen=True, slots=True)
class SuiteResult:
    file: str
    results: tuple[ScenarioResult, ...]

    def count(self, status: RunStatus) -> int:
        return sum(1 for result in self.results if result.status is status)

    @property
    def is_green(self) -> bool:
        """No failures or errors. Deferred scenarios are reported but do not fail the suite."""
        return self.count(RunStatus.FAILED) == 0 and self.count(RunStatus.ERROR) == 0

    @property
    def exit_code(self) -> int:
        return 0 if self.is_green else 1
