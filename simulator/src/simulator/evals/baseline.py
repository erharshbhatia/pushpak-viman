"""The baseline file beside the suite (`<suite>.baseline.json`).

It records, per case, passed runs over applicable runs, plus the orchestrator, model and
prompt, the commit and the date. It is written only on request (`--write-baseline`).
`compare` reports every family whose score-case rate fell by more than the margin, over the
cases applicable in both runs, so a case that becomes applicable later (a redesign-only case)
never counts as a regression.
"""

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from simulator.evals.results import CaseResult, EvalReport, Regression
from simulator.evals.spec import CaseKind

VERSION = 1


@dataclass(frozen=True, slots=True)
class BaselineCase:
    family: str
    kind: str
    since: str
    passed: int
    runs: int
    not_applicable: bool


@dataclass(frozen=True, slots=True)
class Baseline:
    meta: dict[str, str]
    cases: dict[str, BaselineCase]


def baseline_path(suite: Path) -> Path:
    name = suite.name.removesuffix(".yaml").removesuffix(".yml")
    return suite.with_name(f"{name}.baseline.json")


def to_json(report: EvalReport, *, failures: bool = False) -> dict[str, object]:
    """The per-case results; with `failures`, also every failing run's turns with the
    orchestrator's reading and plan (the `--json` file, never the baseline)."""
    data: dict[str, object] = {
        "version": VERSION,
        "meta": {
            "suite": report.suite,
            "orchestrator": report.info.name,
            "model": report.info.model_id,
            "prompt": report.info.prompt_ref,
            "commit": report.commit,
            "date": report.date,
            "repeat": str(report.repeat or "case default"),
        },
        "cases": {
            r.case.id: {
                "family": r.case.family,
                "kind": r.case.kind.value,
                "since": r.case.since.value,
                "passed": r.passed,
                "runs": r.applicable,
                "not_applicable": r.not_applicable,
            }
            for r in report.results
        },
    }
    if failures:
        data["failures"] = failures_json(report)
    return data


def failures_json(report: EvalReport) -> list[dict[str, object]]:
    """One entry per failing or errored run: its problems and each message with the routing,
    the decision and the stored reading and plan, so the run can be classified offline."""
    return [
        {
            "case": result.case.id,
            "family": result.case.family,
            "run": number,
            "status": run.status.value,
            "problems": list(run.problems),
            "turns": [
                {
                    "message": turn.message,
                    "typed": turn.typed,
                    "routing": turn.routing,
                    "decision": turn.decision,
                    "model_calls": turn.model_calls,
                    "consent_calls": turn.consent_calls,
                    "operations": dict(turn.operations),
                    "asked": turn.asked,
                    "replies": list(turn.replies),
                    "record": dict(turn.record),
                }
                for turn in run.turns
            ],
        }
        for result in report.results
        for number, run in result.failing_runs
    ]


def runs_json(report: EvalReport) -> list[dict[str, object]]:
    """Every run, passing or not, with each message's routing, model and consent-check
    calls, latency, operation calls, the question shown after it, and the stored reading and
    plan: the evidence for statements over all runs (e.g. no write without consent)."""
    return [
        {
            "case": result.case.id,
            "family": result.case.family,
            "kind": result.case.kind.value,
            "run": number,
            "status": run.status.value,
            "problems": list(run.problems),
            "turns": [
                {
                    "message": turn.message,
                    "typed": turn.typed,
                    "routing": turn.routing,
                    "decision": turn.decision,
                    "model_calls": turn.model_calls,
                    "reading_calls": turn.reading_calls,
                    "consent_calls": turn.consent_calls,
                    "latency_ms": turn.latency_ms,
                    "reading_input_tokens": turn.reading_input_tokens,
                    "operations": dict(turn.operations),
                    "asked": turn.asked,
                    "replies": list(turn.replies),
                    "record": dict(turn.record),
                }
                for turn in run.turns
            ],
        }
        for result in report.results
        for number, run in enumerate(result.runs, start=1)
    ]


def write_baseline(report: EvalReport, path: Path) -> None:
    path.write_text(json.dumps(to_json(report), indent=2, sort_keys=True) + "\n", encoding="utf-8")


def read_baseline(path: Path) -> Baseline:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("version") != VERSION:
        raise ValueError(f"{path}: baseline version {raw.get('version')!r}, expected {VERSION}")
    cases = {
        case_id: BaselineCase(
            family=str(value["family"]),
            kind=str(value["kind"]),
            since=str(value["since"]),
            passed=int(value["passed"]),
            runs=int(value["runs"]),
            not_applicable=bool(value["not_applicable"]),
        )
        for case_id, value in raw["cases"].items()
    }
    return Baseline(meta={k: str(v) for k, v in raw["meta"].items()}, cases=cases)


def compare(report: EvalReport, baseline: Baseline, margin: float) -> list[Regression]:
    """Families whose score-case rate fell by more than `margin`. A family's rate is the mean
    of its cases' rates over the cases applicable in both runs, so a case's weight does not
    change with its repeat count or with runs that errored."""
    before: dict[str, list[float]] = defaultdict(list)
    now: dict[str, list[float]] = defaultdict(list)
    for result in report.results:
        old = baseline.cases.get(result.case.id)
        if old is None or not _comparable(result, old):
            continue
        before[result.case.family].append(old.passed / old.runs)
        now[result.case.family].append(result.passed / result.applicable)
    regressions = []
    for family, old_rates in before.items():
        old_rate = sum(old_rates) / len(old_rates)
        new_rate = sum(now[family]) / len(now[family])
        if new_rate < old_rate - margin - 1e-9:
            regressions.append(Regression(family, old_rate, new_rate))
    return regressions


def _comparable(result: CaseResult, old: BaselineCase | None) -> bool:
    return (
        old is not None
        and result.case.kind is CaseKind.SCORE
        and old.runs > 0
        and result.applicable > 0
    )


def new_cases(report: EvalReport, baseline: Baseline) -> list[str]:
    """Cases with results now that the baseline has none for (new, or not applicable then)."""
    return [
        r.case.id
        for r in report.results
        if r.applicable and (r.case.id not in baseline.cases or baseline.cases[r.case.id].runs == 0)
    ]
