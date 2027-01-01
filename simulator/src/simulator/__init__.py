"""Scenario runner for graph tests.yaml (graph-format §12).

Load a `tests.yaml` (`load_tests_file`), run it through a `SimulationDriver` and a
`SimulationProbe` (`run_suite`), print `render_report`. The harness implementing the two
ports over the engine, mock, and clock is P8b.
"""

from simulator.driver import ActionFailed, ResolvedEvent, SimulationDriver
from simulator.loader import LoadedSuite, SpecError, find_tests_file, load_tests_file
from simulator.probe import (
    MISSING,
    BindingRecord,
    DecisionRecord,
    Missing,
    Reply,
    SimulationProbe,
    ToolCallRecord,
)
from simulator.report import render_report
from simulator.results import Failure, RunStatus, ScenarioResult, ScenarioRun, SuiteResult
from simulator.runner import ScenarioRunner
from simulator.suite import UnknownScenarios, run_suite, select_scenarios

__all__ = [
    "MISSING",
    "ActionFailed",
    "BindingRecord",
    "DecisionRecord",
    "Failure",
    "LoadedSuite",
    "Missing",
    "Reply",
    "ResolvedEvent",
    "RunStatus",
    "ScenarioResult",
    "ScenarioRun",
    "ScenarioRunner",
    "SimulationDriver",
    "SimulationProbe",
    "SpecError",
    "SuiteResult",
    "ToolCallRecord",
    "UnknownScenarios",
    "find_tests_file",
    "load_tests_file",
    "render_report",
    "run_suite",
    "select_scenarios",
]
