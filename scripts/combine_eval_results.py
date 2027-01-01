"""Combine the per-suite eval results of one run into one report and one data file.

`rengine sim eval` writes a Markdown report and a JSON file per suite. A run of every suite
is kept as two files: `<out>.md` (a score table over all suites, then each suite's report)
and `<out>.json` (each suite's JSON under its file name). Each JSON input needs its Markdown
report beside it (same name, `.md`).

    python scripts/combine_eval_results.py --out results/2026-12-26-main \\
        run/orchestrator.json run/sequencing.json
"""

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path

VERSION = 1
_VERDICT = re.compile(r"^\| Verdict \| (?P<verdict>.*) \|$", re.MULTILINE)
_HEADING = re.compile(r"^(#+) ", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class SuiteResult:
    name: str
    data: dict[str, object]
    report: str

    @property
    def meta(self) -> dict[str, str]:
        meta = self.data.get("meta", {})
        return meta if isinstance(meta, dict) else {}

    @property
    def cases(self) -> dict[str, dict[str, object]]:
        cases = self.data.get("cases", {})
        return cases if isinstance(cases, dict) else {}

    @property
    def passed(self) -> int:
        return sum(int(str(c.get("passed", 0))) for c in self.cases.values())

    @property
    def runs(self) -> int:
        return sum(int(str(c.get("runs", 0))) for c in self.cases.values())

    @property
    def verdict(self) -> str:
        found = _VERDICT.search(self.report)
        return found["verdict"] if found else "n/a"


def load(path: Path) -> SuiteResult:
    unnamed = SuiteResult(
        name=path.stem,
        data=json.loads(path.read_text()),
        report=path.with_suffix(".md").read_text(),
    )
    suite = unnamed.meta.get("suite")
    return SuiteResult(name=suite, data=unnamed.data, report=unnamed.report) if suite else unnamed


def _rate(passed: int, runs: int) -> str:
    return f"{passed}/{runs} ({passed / runs:.0%})" if runs else "n/a"


def _section(result: SuiteResult) -> str:
    body = result.report.split("\n", 1)[1] if result.report.startswith("# ") else result.report
    return f"## {result.name}\n" + _HEADING.sub(lambda m: "#" + m.group(1) + " ", body)


def render(results: list[SuiteResult], title: str) -> str:
    first = results[0].meta
    lines = [
        f"# Eval run: {title}",
        "",
        "| | |",
        "| --- | --- |",
        f"| Date | {first.get('date', 'n/a')} |",
        f"| Commit | `{first.get('commit', 'n/a')}` |",
        f"| Model | `{first.get('model', 'n/a')}` |",
        f"| Runs per case | {first.get('repeat', 'n/a')} |",
        "",
        "## Scores",
        "",
        "| Suite | Cases | Pass rate (all runs) | Verdict |",
        "| --- | --- | --- | --- |",
    ]
    for result in results:
        lines.append(
            f"| {result.name} | {len(result.cases)} | {_rate(result.passed, result.runs)} "
            f"| {result.verdict} |"
        )
    passed = sum(r.passed for r in results)
    runs = sum(r.runs for r in results)
    cases = sum(len(r.cases) for r in results)
    lines += [f"| **All** | {cases} | **{_rate(passed, runs)}** | |", ""]
    return "\n".join(lines) + "\n" + "\n".join(_section(r) for r in results)


def combine(paths: list[Path], out: Path, title: str) -> tuple[Path, Path]:
    results = [load(path) for path in paths]
    markdown = out.with_name(out.name + ".md")
    data = out.with_name(out.name + ".json")
    markdown.write_text(render(results, title))
    combined = {"version": VERSION, "title": title, "suites": {r.name: r.data for r in results}}
    data.write_text(json.dumps(combined, indent=2, sort_keys=True) + "\n")
    return markdown, data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--out", type=Path, required=True, help="Path without extension.")
    parser.add_argument("--title", help="Report title (default: the output name).")
    parser.add_argument("suites", type=Path, nargs="+", help="Per-suite --json files.")
    args = parser.parse_args()
    markdown, data = combine(args.suites, args.out, args.title or args.out.name)
    print(f"{markdown}\n{data}")


if __name__ == "__main__":
    main()
