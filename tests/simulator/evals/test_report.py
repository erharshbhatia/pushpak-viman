"""The Markdown report."""

from simulator.evals.port import OrchestratorInfo
from simulator.evals.report import render_report
from simulator.evals.results import EvalReport, Regression, RunOutcome, RunStatus, verdict
from simulator.evals.spec import CaseKind, Since
from tests.simulator.evals.fakes import result

P, F, NA = RunStatus.PASS, RunStatus.FAIL, RunStatus.NA


def test_report_sections() -> None:
    made = EvalReport(
        suite="s.evals.yaml",
        info=OrchestratorInfo("engine", "model-x", "engine.binding@3"),
        commit="abc",
        date="2026-12-08",
        repeat=3,
        concurrency=4,
        wall_s=12.0,
        results=(
            result("a", (P, F, P)),
            result("g", (P, P), kind=CaseKind.GATE),
            result("r", (F, F), since=Since.REDESIGN),
            result("n", (NA,), since=Since.REDESIGN),
        ),
        titles={"f": "Family F"},
    )
    text = render_report(made, verdict(made))
    assert "`model-x`" in text
    assert "## Behaviour decided before the redesign" in text
    assert "## Behaviour decided in the redesign" in text
    assert "| Family F (`f`) | 2 | 0 | 4/5 (80%) | 2/3 (67%) | 1/1 |" in text
    assert "## Not applicable to this orchestrator" in text
    assert "`n`" in text
    assert "| `r` | f | redesign | score | 0/2 | FAIL problem |" in text
    assert "| Verdict | pass |" in text
    assert "Model calls made | 8" in text


def test_report_against_a_baseline_names_regressions() -> None:
    made = EvalReport(
        suite="s",
        info=OrchestratorInfo("engine", "m", "p"),
        commit="c",
        date="d",
        repeat=None,
        concurrency=1,
        wall_s=0.0,
        results=(result("a", (F,)),),
    )
    regressions = [Regression("f", 0.9, 0.5)]
    text = render_report(made, verdict(made, regressions), regressions=regressions)
    assert "1 family score(s) below baseline" in text


def test_report_shows_errors() -> None:
    errored = result("e", (P,))
    broken = type(errored)(errored.case, (RunOutcome(status=RunStatus.ERROR, problems=("boom",)),))
    made = EvalReport(
        suite="s",
        info=OrchestratorInfo("engine", "m", "p"),
        commit="c",
        date="d",
        repeat=1,
        concurrency=1,
        wall_s=0.0,
        results=(broken,),
    )
    text = render_report(made, verdict(made))
    assert "1 case(s) errored" in text
    assert "0/0 + 1 error" in text


def _with_failure() -> EvalReport:
    from simulator.evals.results import CaseResult, TurnStat

    turn = TurnStat(
        typed=True,
        model_calls=1,
        reading_calls=1,
        latency_ms=90,
        routing="REASK",
        message="yes, that's the one",
        decision="model:form.answer/Reask",
        record={
            "source": "model",
            "reading": {"answer": {"kind": "confirm", "value": "yes"}, "language": "en"},
            "plan": {"rule": "answer.unfit", "action": {"kind": "Reask"}},
        },
    )
    passed = result("p", (P,))
    failed = CaseResult(
        result("k", (P,)).case,
        (
            RunOutcome(status=RunStatus.PASS),
            RunOutcome(status=RunStatus.FAIL, problems=("step 2: routing REASK",), turns=(turn,)),
        ),
    )
    return EvalReport(
        suite="s",
        info=OrchestratorInfo("engine", "m", "p"),
        commit="c",
        date="d",
        repeat=2,
        concurrency=1,
        wall_s=0.0,
        results=(passed, failed),
    )


def test_report_shows_each_failing_run_with_reading_and_plan() -> None:
    made = _with_failure()
    text = render_report(made, verdict(made))
    assert "## Failing runs" in text
    assert "### `k` run 2 (FAIL)" in text
    assert "### `p`" not in text
    row = next(line for line in text.splitlines() if line.startswith("| 1 | yes, that"))
    assert "| REASK | answer.unfit / Reask |" in row
    assert '"answer":{"kind":"confirm","value":"yes"}' in row


def test_report_without_failures_has_no_failing_runs_section() -> None:
    made = EvalReport(
        suite="s",
        info=OrchestratorInfo("engine", "m", "p"),
        commit="c",
        date="d",
        repeat=1,
        concurrency=1,
        wall_s=0.0,
        results=(result("a", (P,)),),
    )
    assert "## Failing runs" not in render_report(made, verdict(made))


def test_json_keeps_failing_runs_only_when_asked() -> None:
    from simulator.evals.baseline import to_json

    made = _with_failure()
    assert "failures" not in to_json(made)
    failures = to_json(made, failures=True)["failures"]
    assert isinstance(failures, list)
    assert len(failures) == 1
    entry = failures[0]
    assert entry["case"] == "k"
    assert entry["run"] == 2
    assert entry["status"] == "FAIL"
    assert entry["turns"][0]["record"]["plan"] == {
        "rule": "answer.unfit",
        "action": {"kind": "Reask"},
    }
    assert entry["turns"][0]["message"] == "yes, that's the one"


def test_runs_json_keeps_every_run_with_its_operations() -> None:
    from simulator.evals.baseline import runs_json

    runs = [entry for entry in runs_json(_with_failure()) if entry["case"] == "k"]
    assert [entry["status"] for entry in runs] == ["PASS", "FAIL"]
    turns = runs[1]["turns"]
    assert isinstance(turns, list)
    turn = turns[0]
    assert isinstance(turn, dict)
    assert {"operations", "consent_calls", "asked", "replies", "record"} <= set(turn)
