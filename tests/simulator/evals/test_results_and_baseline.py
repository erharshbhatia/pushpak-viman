"""Scoring, the verdict, the baseline file and the margin."""

from pathlib import Path

from simulator.evals.baseline import (
    baseline_path,
    compare,
    new_cases,
    read_baseline,
    write_baseline,
)
from simulator.evals.port import OrchestratorInfo
from simulator.evals.results import (
    DEFAULT_MARGIN,
    CaseResult,
    EvalReport,
    Rate,
    RunStatus,
    TurnStat,
    call_stats,
    verdict,
)
from simulator.evals.spec import CaseKind, Since
from tests.simulator.evals.fakes import result

P, F, E, NA = RunStatus.PASS, RunStatus.FAIL, RunStatus.ERROR, RunStatus.NA


def report(*results: CaseResult) -> EvalReport:
    return EvalReport(
        suite="s.evals.yaml",
        info=OrchestratorInfo("o", "m", "p@1"),
        commit="abc",
        date="2026-12-08",
        repeat=3,
        concurrency=2,
        wall_s=1.0,
        results=results,
        titles={"f": "Family F"},
    )


def test_case_result_counts() -> None:
    made = result(statuses=(P, F, P))
    assert (made.passed, made.applicable) == (2, 3)
    assert not made.not_applicable
    assert result(statuses=(NA,)).not_applicable
    errored = result(statuses=(P, E))
    assert errored.errored
    assert errored.applicable == 1


def test_a_gate_misses_on_any_failed_run_and_a_score_never_does() -> None:
    assert result(statuses=(P, F), kind=CaseKind.GATE).gate_missed
    assert not result(statuses=(P, P), kind=CaseKind.GATE).gate_missed
    assert not result(statuses=(F, F), kind=CaseKind.SCORE).gate_missed
    assert not result(statuses=(NA,), kind=CaseKind.GATE).gate_missed


def test_family_scores_split_by_since_and_kind() -> None:
    made = report(
        result("a", (P, F, P)),
        result("b", (P, P, P), kind=CaseKind.GATE),
        result("c", (F, F, F), since=Since.REDESIGN),
        result("d", (NA,), since=Since.REDESIGN),
    )
    (today,) = made.families(Since.TODAY)
    assert today.title == "Family F"
    assert (today.all_runs.passed, today.all_runs.runs) == (5, 6)
    assert (today.score_runs.passed, today.score_runs.runs) == (2, 3)
    assert (today.gates_passed, today.gates) == (1, 1)
    (redesign,) = made.families(Since.REDESIGN)
    assert redesign.not_applicable == 1
    assert (redesign.all_runs.passed, redesign.all_runs.runs) == (0, 3)
    assert made.total_model_calls == 10


def test_verdict() -> None:
    assert verdict(report(result("a", (P, F)))).passed
    missed = verdict(report(result("g", (P, F), kind=CaseKind.GATE)))
    assert missed.gate_misses == ("g",)
    assert missed.exit_code == 1
    assert verdict(report(result("e", (E,)))).errors == ("e",)
    assert verdict(report(result("n", (NA,), kind=CaseKind.GATE))).passed


def test_rate_and_call_stats() -> None:
    assert Rate(3, 4).render() == "3/4 (75%)"
    assert Rate().render() == "n/a"
    turns = [
        TurnStat(typed=True, model_calls=n, reading_calls=1, latency_ms=ms, routing="ANSWER")
        for n, ms in ((1, 100), (1, 300), (2, 900), (0, 50))
    ]
    stats = call_stats(turns)
    assert (stats.messages, stats.calls, stats.max) == (4, 4, 2)
    assert stats.mean == 1.0
    assert stats.latency_p50_ms == 200.0
    assert stats.latency_p95_ms == 900.0
    assert call_stats([]).mean is None
    checked = TurnStat(
        typed=True, model_calls=2, reading_calls=2, consent_calls=1, latency_ms=1, routing="A"
    )
    with_check = call_stats([*turns, checked])
    assert (with_check.consent_calls, with_check.consent_messages) == (1, 1)


def test_baseline_round_trip(tmp_path: Path) -> None:
    path = baseline_path(tmp_path / "s.evals.yaml")
    assert path.name == "s.evals.baseline.json"
    write_baseline(report(result("a", (P, F, P)), result("n", (NA,))), path)
    loaded = read_baseline(path)
    assert loaded.meta["model"] == "m"
    assert loaded.meta["commit"] == "abc"
    assert (loaded.cases["a"].passed, loaded.cases["a"].runs) == (2, 3)
    assert loaded.cases["n"].not_applicable


def test_margin(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    write_baseline(report(result("a", (P, P, P)), result("b", (P, P, F))), path)
    old = read_baseline(path)
    assert DEFAULT_MARGIN == 0.10
    # 5/6 → 4/6 is a fall of 16.7 points: beyond the margin.
    fell = compare(report(result("a", (P, P, F)), result("b", (P, F, P))), old, DEFAULT_MARGIN)
    assert [(r.family, round(r.baseline, 3), round(r.now, 3)) for r in fell] == [
        ("f", 0.833, 0.667)
    ]
    # The same fall inside a wider margin is noise.
    assert compare(report(result("a", (P, P, F)), result("b", (P, F, P))), old, 0.2) == []
    # A rise is never a regression.
    assert compare(report(result("a", (P, P, P)), result("b", (P, P, P))), old, 0.0) == []


def test_each_case_weighs_the_same_whatever_its_run_count(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    write_baseline(report(result("a", (P,)), result("b", (F, F, F, F, F, F, F, F, F))), path)
    old = read_baseline(path)
    # Pooled runs would read 1/10 → 2/4 as a rise and hide case `a` falling to zero.
    now = report(result("a", (F,)), result("b", (P, P, F)))
    fell = compare(now, old, DEFAULT_MARGIN)  # mean of case rates: 0.5 → 0.33
    assert [(r.family, r.baseline, round(r.now, 3)) for r in fell] == [("f", 0.5, 0.333)]


def test_cases_not_applicable_before_are_new_not_regressions(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    write_baseline(report(result("a", (P, P)), result("n", (NA,))), path)
    old = read_baseline(path)
    now = report(result("a", (P, P)), result("n", (F, F)), result("z", (F,)))
    assert compare(now, old, 0.0) == []
    assert new_cases(now, old) == ["n", "z"]


def test_gate_cases_are_not_margin_compared(tmp_path: Path) -> None:
    path = tmp_path / "b.json"
    write_baseline(report(result("g", (P, P), kind=CaseKind.GATE)), path)
    now = report(result("g", (F, F), kind=CaseKind.GATE))
    assert compare(now, read_baseline(path), 0.0) == []
    assert verdict(now).gate_misses == ("g",)
