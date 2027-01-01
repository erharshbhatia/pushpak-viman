"""The eval report, as Markdown (printed and saved).

Behaviour decided before the redesign and behaviour the redesign introduces are reported in
separate tables, so a "before" run reads as a regression guard plus the number to beat.
Cases the orchestrator cannot host are listed as not applicable, apart from failures.
"""

import json
from collections.abc import Mapping, Sequence

from pydantic import JsonValue

from simulator.evals.baseline import Baseline
from simulator.evals.results import (
    CallStats,
    CaseResult,
    EvalReport,
    FamilyScore,
    Regression,
    RunStatus,
    Verdict,
    call_stats,
)
from simulator.evals.spec import CaseKind, Since


def render_report(
    report: EvalReport,
    verdict: Verdict,
    *,
    baseline: Baseline | None = None,
    regressions: Sequence[Regression] = (),
    margin: float | None = None,
) -> str:
    lines = [
        f"# Orchestrator evals: {report.suite}",
        "",
        "| | |",
        "| --- | --- |",
        f"| Date | {report.date} |",
        f"| Commit | `{report.commit}` |",
        f"| Orchestrator | {report.info.name} (prompt `{report.info.prompt_ref}`) |",
        f"| Model (orchestrator tier) | `{report.info.model_id}` |",
        f"| Runs per case | {report.repeat or 'case default'} |",
        f"| Parallel | {report.concurrency} |",
        f"| Wall time | {report.wall_s:.0f} s |",
        f"| Cases | {len(report.results)} ({_na_count(report.results)} not applicable) |",
        f"| Model calls made | {report.total_model_calls} |",
        f"| Runs skipped (no model) | {_skipped_count(report.results)} |",
        f"| Verdict | {_verdict_text(verdict)} |",
        "",
    ]
    lines += _redesign_gate_note(report, verdict)
    lines += _totals(report)
    for since, heading in (
        (Since.TODAY, "Behaviour decided before the redesign"),
        (Since.REDESIGN, "Behaviour decided in the redesign"),
    ):
        lines += ["", f"## {heading}", ""]
        lines += _family_table(report.families(since))
    lines += ["", "## Model calls per message", ""]
    lines += _call_table(report)
    lines += _not_applicable(report.results)
    lines += _comparison(baseline, regressions, margin)
    lines += ["", "## Cases", ""]
    lines += _case_table(report.results)
    lines += _failing_runs(report.results)
    return "\n".join(lines) + "\n"


def _verdict_text(verdict: Verdict) -> str:
    if verdict.passed:
        return "pass"
    parts = []
    if verdict.gate_misses:
        parts.append(f"{len(verdict.gate_misses)} gate case(s) missed a run")
    if verdict.regressions:
        parts.append(f"{len(verdict.regressions)} family score(s) below baseline")
    if verdict.errors:
        parts.append(f"{len(verdict.errors)} case(s) errored")
    return "fail: " + "; ".join(parts)


def _redesign_gate_note(report: EvalReport, verdict: Verdict) -> list[str]:
    """Gate cases decided in the redesign are expected to miss on an orchestrator built
    before it; say how many of the misses are those, so a "before" verdict reads right."""
    redesign = {r.case.id for r in report.results if r.case.since is Since.REDESIGN}
    expected = [case_id for case_id in verdict.gate_misses if case_id in redesign]
    if not expected:
        return []
    return [
        f"Of the gate misses, {len(expected)} are behaviour decided in the redesign "
        f"({', '.join(f'`{i}`' for i in expected)}); an orchestrator built before it is "
        "expected to miss them.",
        "",
    ]


def _na_count(results: Sequence[CaseResult]) -> int:
    return sum(r.not_applicable for r in results)


def _totals(report: EvalReport) -> list[str]:
    lines = ["| Part | Cases | Pass rate (all runs) | Gates passed |", "| --- | --- | --- | --- |"]
    for since in Since:
        chosen = [r for r in report.results if r.case.since is since]
        applicable = [r for r in chosen if not r.not_applicable]
        passed = sum(f.all_runs.passed for f in report.families(since))
        runs = sum(f.all_runs.runs for f in report.families(since))
        gates = [r for r in applicable if r.case.kind is CaseKind.GATE and r.applicable]
        gate_text = f"{sum(not r.gate_missed for r in gates)}/{len(gates)}"
        rate_text = f"{passed}/{runs} ({passed / runs:.0%})" if runs else "n/a"
        lines.append(
            f"| {since.value} | {len(chosen)} ({len(chosen) - len(applicable)} n/a) "
            f"| {rate_text} | {gate_text} |"
        )
    return lines


def _family_table(scores: list[FamilyScore]) -> list[str]:
    if not scores:
        return ["None."]
    lines = [
        "| Family | Cases | n/a | Pass rate (all runs) | Score cases | Gates passed "
        "| Model calls per typed message (mean / max) | Latency p50 / p95 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for score in scores:
        lines.append(
            f"| {score.title} (`{score.family}`) | {score.cases} | {score.not_applicable} "
            f"| {score.all_runs.render()} | {score.score_runs.render()} "
            f"| {score.gates_passed}/{score.gates} | {_calls(score.typed)} "
            f"| {_latency(score.typed)} |"
        )
    return lines


def _calls(stats: CallStats) -> str:
    if stats.mean is None:
        return "n/a"
    return f"{stats.mean:.2f} / {stats.max}"


def _latency(stats: CallStats) -> str:
    if stats.latency_p50_ms is None or stats.latency_p95_ms is None:
        return "n/a"
    return f"{stats.latency_p50_ms / 1000:.1f} s / {stats.latency_p95_ms / 1000:.1f} s"


def _call_table(report: EvalReport) -> list[str]:
    turns = [t for r in report.results for t in r.turns]
    lines = [
        "| Messages | Count | Model calls | of which orchestrator | of which consent check "
        "| Mean per message | p50 | Max | Latency p50 / p95 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, chosen in (
        ("Typed", [t for t in turns if t.typed]),
        ("Taps", [t for t in turns if not t.typed]),
    ):
        stats = call_stats(chosen)
        mean = "n/a" if stats.mean is None else f"{stats.mean:.2f}"
        lines.append(
            f"| {name} | {stats.messages} | {stats.calls} | {stats.reading_calls} "
            f"| {stats.consent_calls} ({stats.consent_messages} messages) | {mean} "
            f"| {stats.p50 if stats.p50 is not None else 'n/a'} "
            f"| {stats.max if stats.max is not None else 'n/a'} | {_latency(stats)} |"
        )
    lines += [
        "",
        "Latency is wall time from sending a message to the stored reply, in process, "
        "with the real model; it includes node-level model calls. The consent check "
        "(`typed_consent: verified`) is counted in the turn whose typed yes it checked.",
    ]
    return lines


def _not_applicable(results: Sequence[CaseResult]) -> list[str]:
    chosen = [r for r in results if r.not_applicable]
    if not chosen:
        return []
    lines = ["", "## Not applicable to this orchestrator", ""]
    reasons: dict[str, list[str]] = {}
    for result in chosen:
        reasons.setdefault(result.first_problem, []).append(result.case.id)
    for reason, ids in reasons.items():
        lines.append(f"- {reason}: {', '.join(f'`{i}`' for i in ids)}")
    return lines


def _comparison(
    baseline: Baseline | None, regressions: Sequence[Regression], margin: float | None
) -> list[str]:
    if baseline is None:
        return []
    lines = [
        "",
        "## Against the baseline",
        "",
        f"Baseline: commit `{baseline.meta.get('commit')}`, {baseline.meta.get('date')}, "
        f"model `{baseline.meta.get('model')}`; margin {margin}.",
        "",
    ]
    if not regressions:
        return [*lines, "No family score fell by more than the margin."]
    for item in regressions:
        lines.append(f"- `{item.family}`: {item.baseline:.0%} → {item.now:.0%}")
    return lines


def _skipped_count(results: Sequence[CaseResult]) -> int:
    return sum(result.count(RunStatus.SKIPPED) for result in results)


def _case_table(results: Sequence[CaseResult]) -> list[str]:
    lines = [
        "| Case | Family | Since | Kind | Passed | First problem |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for result in results:
        if result.not_applicable:
            passed = "n/a"
        elif result.errored:
            passed = f"{result.passed}/{result.applicable} + {result.count(RunStatus.ERROR)} error"
        else:
            passed = f"{result.passed}/{result.applicable}"
        if result.count(RunStatus.SKIPPED):
            passed += f" + {result.count(RunStatus.SKIPPED)} skipped"
        problem = result.first_problem.replace("|", "\\|").replace("\n", " ")
        problem = "" if result.not_applicable else problem
        lines.append(
            f"| `{result.case.id}` | {result.case.family} | {result.case.since.value} "
            f"| {result.case.kind.value} | {passed} | {problem} |"
        )
    return lines


READING_CHARS = 600
"""How much of a reading the Markdown shows; the `--json` file keeps all of it."""


def _failing_runs(results: Sequence[CaseResult]) -> list[str]:
    """Each failing or errored run, message by message, with the routing, the rule and
    action, and the reading, so a failure can be classified from the report."""
    chosen = [(r, number, run) for r in results for number, run in r.failing_runs]
    if not chosen:
        return []
    lines = ["", "## Failing runs", ""]
    for result, number, run in chosen:
        lines += ["", f"### `{result.case.id}` run {number} ({run.status.value})", ""]
        lines += [f"- {_cell(problem)}" for problem in run.problems]
        if not run.turns:
            continue
        lines += [
            "",
            "| # | Message | Routing | Rule / action | Reading |",
            "| --- | --- | --- | --- | --- |",
        ]
        for index, turn in enumerate(run.turns, start=1):
            lines.append(
                f"| {index} | {_cell(turn.message)} | {turn.routing} "
                f"| {_cell(_rule_action(turn.record) or turn.decision)} "
                f"| {_cell(_reading_text(turn.record))} |"
            )
    return lines


def _rule_action(record: Mapping[str, JsonValue]) -> str:
    plan = record.get("plan")
    if not isinstance(plan, Mapping):
        return ""
    action = plan.get("action")
    kind = action.get("kind") if isinstance(action, Mapping) else action
    return f"{plan.get('rule')} / {kind}"


def _reading_text(record: Mapping[str, JsonValue]) -> str:
    """The reading (or the form matched, or the failed attempts when no model answered)."""
    parts: dict[str, JsonValue] = {}
    for key in ("reading", "form", "proposed", "start_inputs", "failure"):
        if key in record:
            parts[key] = record[key]
    if "reading" not in record and "attempts" in record:
        parts["attempts"] = record["attempts"]
    if not parts:
        return ""
    text = json.dumps(parts, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return text if len(text) <= READING_CHARS else text[: READING_CHARS - 1] + "…"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
