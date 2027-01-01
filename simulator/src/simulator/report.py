"""Console report: one line per scenario, and for each failure the reason, where it is in
`tests.yaml`, and the transcript of the first run that did not pass .

JUnit XML is deferred (poc-01 §3.2).
"""

from simulator.results import RunStatus, ScenarioResult, SuiteResult

_LABELS = {
    RunStatus.PASSED: "PASS ",
    RunStatus.FAILED: "FAIL ",
    RunStatus.ERROR: "ERROR",
    RunStatus.DEFERRED: "DEFER",
}


def render_report(result: SuiteResult) -> str:
    lines = [f"{result.file}: {len(result.results)} scenario(s)"]
    for scenario in result.results:
        lines.append(_headline(scenario))
        if scenario.status is not RunStatus.PASSED:
            lines.extend(_details(scenario))
    lines.append(_summary(result))
    return "\n".join(lines)


def _headline(scenario: ScenarioResult) -> str:
    runs = f"{scenario.passed_runs}/{len(scenario.runs)} runs passed"
    return f"{_LABELS[scenario.status]} {scenario.scenario_id}  {scenario.title}  ({runs})"


def _details(scenario: ScenarioResult) -> list[str]:
    run = scenario.first_unpassed
    if run is None:
        return []
    lines = [f"    run {run.attempt}: {run.status.value}"]
    for failure in run.failures:
        entry = f" script[{failure.entry_index}]" if failure.entry_index is not None else ""
        lines.append(f"    {failure.where()}{entry}: {failure.message}")
    if run.status is not RunStatus.DEFERRED:
        lines.append("    transcript:")
        lines.append(run.transcript.render(indent="      "))
    return lines


def _summary(result: SuiteResult) -> str:
    counts = ", ".join(
        f"{result.count(status)} {status.value.lower()}"
        for status in (RunStatus.PASSED, RunStatus.FAILED, RunStatus.ERROR, RunStatus.DEFERRED)
    )
    verdict = "OK" if result.is_green else "FAILED"
    return f"{verdict}: {counts}"
