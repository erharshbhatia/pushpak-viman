"""`rengine sim eval`: load the eval file, run the cases with the real model, compare with
the baseline, print and save the report.

Exit codes: 0 the verdict passed; 1 a gate case missed a run, a family fell below the
baseline by more than the margin, or a run errored; 2 a usage or file error (including no
`GOOGLE_API_KEY`: nothing is run and no baseline is written).

`--parallel N` runs up to N conversations at once (each in its own world); `--no-model` runs
every case with empty readings instead of the model: the checks after a typed message are
`SKIPPED`, nothing is compared with or written to the baseline, and only errors and failed
button-path checks fail the verdict.
"""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from engine.domain.clock import SystemClock
from simulator.evals.baseline import (
    baseline_path,
    compare,
    read_baseline,
    runs_json,
    to_json,
    write_baseline,
)
from simulator.evals.engine_adapter import EngineOrchestrator
from simulator.evals.loader import EvalFileError, load_eval_file
from simulator.evals.report import render_report
from simulator.evals.results import EvalReport, RunOutcome, verdict
from simulator.evals.runner import run_cases
from simulator.evals.spec import EvalCase

USAGE_ERROR = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class EvalOptions:
    suite: Path
    model: str | None = None
    repeat: int | None = None
    cases: tuple[str, ...] = ()
    families: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    concurrency: int = 1
    """`--parallel`: conversations at once (1 = one after another)."""
    model_on: bool = True
    """False with `--no-model`."""
    baseline: Path | None = None
    write_baseline: bool = False
    margin: float = 0.10
    markdown: Path | None = None
    json_out: Path | None = None
    runs_json_out: Path | None = None


async def run_eval(options: EvalOptions, echo: Callable[[str], None]) -> int:
    try:
        suite = load_eval_file(options.suite)
        cases = suite.select(cases=options.cases, families=options.families, tags=options.tags)
    except EvalFileError as error:
        echo(str(error))
        return USAGE_ERROR
    if not cases:
        echo("no case matches the filters")
        return USAGE_ERROR
    repo = Path.cwd()
    orchestrator = EngineOrchestrator(
        repo=repo,
        graphs_root=suite.graphs_root,
        model_id=options.model,
        world=suite.spec.world,
        model=options.model_on,
    )
    if not options.model_on and options.write_baseline:
        echo("--no-model runs judge no model: they cannot be a baseline.")
        return USAGE_ERROR
    if options.model_on and not orchestrator.model_configured:
        echo("GOOGLE_API_KEY is not set: evals judge the real model only; none run.")
        return USAGE_ERROR
    known = options.baseline or baseline_path(options.suite)
    if options.baseline is not None and not known.exists() and not options.write_baseline:
        echo(f"baseline file not found: {known}")
        return USAGE_ERROR
    compared = options.model_on and known.exists() and not options.write_baseline
    baseline = read_baseline(known) if compared else None

    def progress(case: EvalCase, number: int, outcome: RunOutcome) -> None:
        echo(f"  {case.id} run {number}: {outcome.status.value}")

    ran = await run_cases(
        cases,
        orchestrator,
        repeat=options.repeat,
        concurrency=options.concurrency,
        model=options.model_on,
        progress=progress,
    )
    report = EvalReport(
        suite=options.suite.name,
        info=orchestrator.info,
        commit=_commit(repo),
        date=SystemClock().now().strftime("%Y-%m-%d %H:%M UTC"),
        repeat=options.repeat,
        concurrency=options.concurrency,
        wall_s=ran.wall_s,
        results=ran.results,
        titles={key: family.title for key, family in suite.spec.families.items()},
    )
    regressions = compare(report, baseline, options.margin) if baseline is not None else []
    outcome = verdict(report, regressions)
    text = render_report(
        report, outcome, baseline=baseline, regressions=regressions, margin=options.margin
    )
    echo(text)
    if options.markdown is not None:
        options.markdown.write_text(text, encoding="utf-8")
    if options.json_out is not None:
        data = to_json(report, failures=True)
        options.json_out.write_text(json.dumps(data, indent=2) + "\n", "utf-8")
    if options.runs_json_out is not None:
        options.runs_json_out.write_text(json.dumps(runs_json(report), indent=1) + "\n", "utf-8")
    if options.write_baseline:
        write_baseline(report, known)
        echo(f"baseline written: {known}")
    return outcome.exit_code


def _commit(repo: Path) -> str:
    try:
        done = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    dirty = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=no"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    return done.stdout.strip() + ("+changes" if dirty else "")
