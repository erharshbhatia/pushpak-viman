"""Run a loaded `tests.yaml`: select scenarios, apply the repeat loop, collect results.

Repeat semantics (poc-01 §2.3): each scenario runs `repeat` times — its own
`repeat` field, or `--repeat N` when given, which overrides it — and passes only when every
run passes. All runs execute even after a failure, so the report shows the flip rate (`2/3`).
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial

from simulator.driver import SimulationDriver
from simulator.loader import LoadedSuite
from simulator.probe import SimulationProbe
from simulator.results import ScenarioResult, ScenarioRun, SuiteResult
from simulator.runner import ScenarioRunner
from simulator.spec import Scenario

type RunListener = Callable[[ScenarioRun], None]
"""Called after every run (e.g. to print progress while real-model runs are slow)."""


@dataclass(frozen=True, slots=True)
class UnknownScenarios:
    """`--scenario` named ids that the `tests.yaml` does not define."""

    ids: tuple[str, ...]
    known: tuple[str, ...]

    @property
    def reason(self) -> str:
        return f"unknown scenario id(s) {', '.join(self.ids)}; known: {', '.join(self.known)}"


def select_scenarios(
    loaded: LoadedSuite, scenario_ids: Sequence[str] = ()
) -> list[tuple[int, Scenario]] | UnknownScenarios:
    """`(index in the file, scenario)` for the requested ids (all when none are given)."""
    indexed = list(enumerate(loaded.suite.scenarios))
    if not scenario_ids:
        return indexed
    known = tuple(scenario.id for scenario in loaded.suite.scenarios)
    unknown = tuple(sid for sid in scenario_ids if sid not in known)
    if unknown:
        return UnknownScenarios(unknown, known)
    wanted = set(scenario_ids)
    return [(index, scenario) for index, scenario in indexed if scenario.id in wanted]


async def run_suite(
    loaded: LoadedSuite,
    *,
    driver: SimulationDriver,
    probe: SimulationProbe,
    repeat: int | None = None,
    scenario_ids: Sequence[str] = (),
    on_run: RunListener | None = None,
) -> SuiteResult | UnknownScenarios:
    """Run the selected scenarios in file order; `repeat` (≥ 1) overrides each scenario's."""
    if repeat is not None and repeat < 1:
        raise ValueError("repeat must be at least 1")
    selected = select_scenarios(loaded, scenario_ids)
    if isinstance(selected, UnknownScenarios):
        return selected
    runner = ScenarioRunner(driver=driver, probe=probe)
    results: list[ScenarioResult] = []
    for index, scenario in selected:
        runs: list[ScenarioRun] = []
        for attempt in range(1, (repeat or scenario.repeat) + 1):
            run = await runner.run(
                scenario,
                attempt=attempt,
                locate_entry=partial(loaded.entry_location, index),
                assert_location=loaded.assert_location(index),
            )
            runs.append(run)
            if on_run is not None:
                on_run(run)
        results.append(ScenarioResult(scenario.id, scenario.title, tuple(runs)))
    return SuiteResult(file=str(loaded.path), results=tuple(results))
