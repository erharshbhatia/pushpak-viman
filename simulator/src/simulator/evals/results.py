"""Eval results: runs, cases, families, and the verdict.

A case result is passed runs over applicable runs. A run is `PASS`, `FAIL`, `ERROR` (the
harness or a scripted step broke: never read as a model result) or `NA` (the orchestrator
cannot host the case, e.g. its graphs use declarations it lacks). The verdict fails when a
`gate` case misses a run, when a family's score falls below the baseline by more than the
margin, or when any run errored.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from statistics import median

from pydantic import JsonValue

from simulator.evals.port import OrchestratorInfo
from simulator.evals.spec import CaseKind, EvalCase, Since

DEFAULT_MARGIN = 0.10
"""A family score may move ten points before it fails."""


class RunStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    NA = "NA"
    SKIPPED = "SKIPPED"
    """Run without a model (`--no-model`): the script played, but the checks after a typed
    message were not judged. Neither passed nor applicable."""


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnStat:
    """One message of a run, for the model-call and latency numbers."""

    typed: bool
    model_calls: int
    reading_calls: int
    latency_ms: int
    routing: str
    message: str = ""
    """What the customer typed, or `[tap <label or intent>]`."""
    decision: str = ""
    """The adapter's short record of the decision (e.g. `model:answer/Deliver`)."""
    record: Mapping[str, JsonValue] = field(default_factory=dict)
    """The orchestrator's reading and plan for this message; report only."""
    consent_calls: int = 0
    """The share of `reading_calls` spent checking a typed yes to a gated write."""
    operations: Mapping[str, int] = field(default_factory=dict)
    """Operation calls made while this message was handled."""
    reading_input_tokens: int = 0
    """Input tokens of the orchestrator's own model calls (report only)."""
    asked: str = ""
    """The question shown after this message (`graph/node`), so the next message's
    pending question is known offline."""
    replies: tuple[str, ...] = ()
    """What the customer was sent after this message, for reading a run back (report only)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class RunOutcome:
    status: RunStatus
    problems: tuple[str, ...] = ()
    turns: tuple[TurnStat, ...] = ()


@dataclass(frozen=True, slots=True)
class CaseResult:
    case: EvalCase
    runs: tuple[RunOutcome, ...]

    def count(self, status: RunStatus) -> int:
        return sum(run.status is status for run in self.runs)

    @property
    def passed(self) -> int:
        return self.count(RunStatus.PASS)

    @property
    def applicable(self) -> int:
        """Runs that produced a model-judged result (PASS or FAIL)."""
        return self.passed + self.count(RunStatus.FAIL)

    @property
    def not_applicable(self) -> bool:
        return bool(self.runs) and all(run.status is RunStatus.NA for run in self.runs)

    @property
    def errored(self) -> bool:
        return any(run.status is RunStatus.ERROR for run in self.runs)

    @property
    def gate_missed(self) -> bool:
        return self.case.kind is CaseKind.GATE and self.applicable > self.passed

    @property
    def first_problem(self) -> str:
        for run in self.runs:
            if run.problems:
                return run.problems[0]
        return ""

    @property
    def turns(self) -> list[TurnStat]:
        return [turn for run in self.runs for turn in run.turns]

    @property
    def failing_runs(self) -> list[tuple[int, RunOutcome]]:
        """(1-based run number, run) of every run that failed or errored."""
        return [
            (number, run)
            for number, run in enumerate(self.runs, start=1)
            if run.status in (RunStatus.FAIL, RunStatus.ERROR)
        ]


@dataclass(frozen=True, slots=True)
class Rate:
    passed: int = 0
    runs: int = 0

    @property
    def value(self) -> float | None:
        return self.passed / self.runs if self.runs else None

    def __add__(self, other: "Rate") -> "Rate":
        return Rate(self.passed + other.passed, self.runs + other.runs)

    def render(self) -> str:
        value = self.value
        return "n/a" if value is None else f"{self.passed}/{self.runs} ({value:.0%})"


def rate(results: Iterable[CaseResult]) -> Rate:
    total = Rate()
    for result in results:
        total += Rate(result.passed, result.applicable)
    return total


@dataclass(frozen=True, slots=True)
class CallStats:
    """Model calls per message and latency, over typed messages or taps."""

    messages: int
    calls: int
    reading_calls: int
    mean: float | None
    p50: float | None
    max: int | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    consent_calls: int = 0
    """Of `reading_calls`, the consent checks of a typed yes to a gated write."""
    consent_messages: int = 0
    """Messages on which a consent check ran."""


def call_stats(turns: Sequence[TurnStat]) -> CallStats:
    if not turns:
        return CallStats(0, 0, 0, None, None, None, None, None, 0, 0)
    calls = [turn.model_calls for turn in turns]
    latencies = sorted(turn.latency_ms for turn in turns)
    p95 = latencies[min(len(latencies) - 1, round(0.95 * (len(latencies) - 1)))]
    return CallStats(
        messages=len(turns),
        calls=sum(calls),
        reading_calls=sum(turn.reading_calls for turn in turns),
        mean=sum(calls) / len(calls),
        p50=float(median(calls)),
        max=max(calls),
        latency_p50_ms=float(median(latencies)),
        latency_p95_ms=float(p95),
        consent_calls=sum(turn.consent_calls for turn in turns),
        consent_messages=sum(1 for turn in turns if turn.consent_calls),
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class FamilyScore:
    family: str
    title: str
    cases: int
    not_applicable: int
    all_runs: Rate
    """Gate and score cases."""
    score_runs: Rate
    """Score cases only: what the baseline margin applies to."""
    gates_passed: int
    gates: int
    """Applicable gate cases."""
    typed: CallStats


@dataclass(frozen=True, slots=True, kw_only=True)
class EvalReport:
    suite: str
    info: OrchestratorInfo
    commit: str
    date: str
    repeat: int | None
    concurrency: int
    wall_s: float
    results: tuple[CaseResult, ...]
    titles: dict[str, str] = field(default_factory=dict)
    """Family id → title."""

    def families(self, since: Since | None = None) -> list[FamilyScore]:
        scores = []
        for family in dict.fromkeys(r.case.family for r in self.results):
            chosen = [
                r
                for r in self.results
                if r.case.family == family and (since is None or r.case.since is since)
            ]
            if chosen:
                scores.append(self._score(family, chosen))
        return scores

    def _score(self, family: str, chosen: list[CaseResult]) -> FamilyScore:
        gates = [r for r in chosen if r.case.kind is CaseKind.GATE and r.applicable]
        return FamilyScore(
            family=family,
            title=self.titles.get(family, family),
            cases=len(chosen),
            not_applicable=sum(r.not_applicable for r in chosen),
            all_runs=rate(chosen),
            score_runs=rate(r for r in chosen if r.case.kind is CaseKind.SCORE),
            gates_passed=sum(not r.gate_missed for r in gates),
            gates=len(gates),
            typed=call_stats([t for r in chosen for t in r.turns if t.typed]),
        )

    @property
    def total_model_calls(self) -> int:
        return sum(turn.model_calls for r in self.results for turn in r.turns)

    @property
    def errors(self) -> list[CaseResult]:
        return [r for r in self.results if r.errored]


@dataclass(frozen=True, slots=True)
class Regression:
    family: str
    baseline: float
    now: float


@dataclass(frozen=True, slots=True)
class Verdict:
    gate_misses: tuple[str, ...]
    regressions: tuple[Regression, ...]
    errors: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not (self.gate_misses or self.regressions or self.errors)

    @property
    def exit_code(self) -> int:
        return 0 if self.passed else 1


def verdict(report: EvalReport, regressions: Sequence[Regression] = ()) -> Verdict:
    return Verdict(
        gate_misses=tuple(r.case.id for r in report.results if r.gate_missed),
        regressions=tuple(regressions),
        errors=tuple(r.case.id for r in report.errors),
    )
