"""Suite runs: scenario selection, repeat semantics (3 runs in a row, poc-01 §2.3), report."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from engine.domain.traversal import TraversalStatus
from simulator.loader import LoadedSuite, load_tests_file
from simulator.report import render_report
from simulator.results import RunStatus, ScenarioRun, SuiteResult
from simulator.suite import RunListener, UnknownScenarios, run_suite, select_scenarios
from tests.simulator.fakes import FakeWorld

TESTS = """\
scenarios:
  - id: S1
    title: greets
    script:
      - user: hi
      - expect: {says: [hello]}
  - id: S2
    title: flips on the second run
    repeat: 3
    script:
      - user: hi
      - expect: {cursor: menu}
  - id: S3
    title: needs a crash
    script:
      - crash: worker
"""


def _loaded(tmp_path: Path) -> LoadedSuite:
    path = tmp_path / "tests.yaml"
    path.write_text(TESTS, encoding="utf-8")
    loaded = load_tests_file(path)
    assert isinstance(loaded, LoadedSuite), loaded
    return loaded


def _flaky_world() -> FakeWorld:
    """Replies `hello` and lands on `menu`, except on the second run of each scenario."""

    def greet(world: FakeWorld) -> None:
        world.say("hello there")
        second_run = world.starts_by_scenario[world.scenario_id or ""] == 2
        cursor = "small_talk" if second_run else "menu"
        world.move(cursor, TraversalStatus.AWAITING_INPUT)

    return FakeWorld(on_user={"hi": greet})


async def _run(
    tmp_path: Path,
    *,
    repeat: int | None = None,
    scenario_ids: Sequence[str] = (),
    on_run: RunListener | None = None,
) -> tuple[SuiteResult, FakeWorld]:
    world = _flaky_world()
    result = await run_suite(
        _loaded(tmp_path),
        driver=world,
        probe=world,
        repeat=repeat,
        scenario_ids=scenario_ids,
        on_run=on_run,
    )
    assert isinstance(result, SuiteResult), result
    return result, world


async def test_each_scenario_runs_its_own_repeat_count(tmp_path: Path) -> None:
    result, world = await _run(tmp_path)

    assert [len(r.runs) for r in result.results] == [1, 3, 1]
    assert world.runs_started == world.runs_ended == 5


async def test_repeat_option_overrides_and_one_flip_fails_the_scenario(tmp_path: Path) -> None:
    runs: list[ScenarioRun] = []

    result, _ = await _run(tmp_path, repeat=3, scenario_ids=["S1", "S2"], on_run=runs.append)

    s1, s2 = result.results
    assert (s1.status, s1.passed_runs) == (RunStatus.PASSED, 3)
    assert (s2.status, s2.passed_runs) == (RunStatus.FAILED, 2)
    assert [(run.scenario_id, run.attempt) for run in runs] == [
        ("S1", 1),
        ("S1", 2),
        ("S1", 3),
        ("S2", 1),
        ("S2", 2),
        ("S2", 3),
    ]
    assert result.exit_code == 1


async def test_deferred_scenarios_do_not_fail_the_suite(tmp_path: Path) -> None:
    result, _ = await _run(tmp_path, scenario_ids=["S3", "S1"])

    assert [r.scenario_id for r in result.results] == ["S1", "S3"]
    assert result.results[1].status is RunStatus.DEFERRED
    assert result.is_green
    assert result.exit_code == 0


def test_unknown_scenario_ids_are_reported(tmp_path: Path) -> None:
    selected = select_scenarios(_loaded(tmp_path), ["S9"])

    assert isinstance(selected, UnknownScenarios)
    assert selected.reason == "unknown scenario id(s) S9; known: S1, S2, S3"


async def test_repeat_below_one_is_a_programming_error(tmp_path: Path) -> None:
    world = FakeWorld()
    with pytest.raises(ValueError, match="at least 1"):
        await run_suite(_loaded(tmp_path), driver=world, probe=world, repeat=0)


async def test_report_shows_pass_fail_counts_location_and_transcript(tmp_path: Path) -> None:
    result, _ = await _run(tmp_path, repeat=2)

    report = render_report(result)

    lines = report.splitlines()
    assert lines[0].endswith("tests.yaml: 3 scenario(s)")
    assert "PASS  S1  greets  (2/2 runs passed)" in lines
    assert "FAIL  S2  flips on the second run  (1/2 runs passed)" in lines
    assert "DEFER S3  needs a crash  (0/2 runs passed)" in lines
    assert (
        f"    {tmp_path / 'tests.yaml'}:12 script[1]: cursor: expected menu, got small_talk"
        in lines
    )
    assert "      > user: hi" in lines
    assert "      < reply: hello there" in lines
    assert lines[-1] == "FAILED: 1 passed, 1 failed, 0 error, 1 deferred"
