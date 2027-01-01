"""Offline tests for combining per-suite eval results into one report."""

import json
from pathlib import Path

from scripts.combine_eval_results import combine


def _suite(directory: Path, name: str, cases: dict[str, tuple[int, int]], verdict: str) -> Path:
    data = {
        "version": 1,
        "meta": {"suite": f"{name}.evals.yaml", "commit": "abc1234", "date": "2026-12-26"},
        "cases": {
            case: {"family": "f", "kind": "score", "passed": passed, "runs": runs}
            for case, (passed, runs) in cases.items()
        },
    }
    path = directory / f"{name}.json"
    path.write_text(json.dumps(data))
    report = f"# Orchestrator evals: {name}.evals.yaml\n\n| Verdict | {verdict} |\n\n## Cases\n"
    path.with_suffix(".md").write_text(report)
    return path


def test_one_report_and_one_data_file_cover_every_suite(tmp_path: Path) -> None:
    first = _suite(tmp_path, "one", {"a": (3, 3), "b": (1, 3)}, "pass")
    second = _suite(tmp_path, "two", {"c": (0, 0), "d": (2, 3)}, "fail: 1 case(s) errored")

    markdown, data = combine([first, second], tmp_path / "run", "main")

    assert (markdown.name, data.name) == ("run.md", "run.json")
    text = markdown.read_text()
    assert "| one.evals.yaml | 2 | 4/6 (67%) | pass |" in text
    assert "| two.evals.yaml | 2 | 2/3 (67%) | fail: 1 case(s) errored |" in text
    assert "| **All** | 4 | **6/9 (67%)** | |" in text
    assert "## one.evals.yaml\n" in text
    assert "### Cases" in text  # each suite's headings sit one level under its section
    assert "# Orchestrator evals" not in text
    combined = json.loads(data.read_text())
    assert set(combined["suites"]) == {"one.evals.yaml", "two.evals.yaml"}
    assert combined["suites"]["two.evals.yaml"]["cases"]["d"]["passed"] == 2
