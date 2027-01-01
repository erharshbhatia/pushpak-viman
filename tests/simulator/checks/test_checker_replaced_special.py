"""A new workflow that replaces the pinned emergency graph under another id runs in the check and test-chat worlds, not the old graph."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

from engine.domain.graph_record import PublishedGraph
from engine.settings import Settings
from simulator.checker import replaced_special, take_over_special
from simulator.harness.config import HarnessConfig
from simulator.harness.engine import harness_settings


def _row(graph_id: str, version: int, intent: str) -> PublishedGraph:
    row = SimpleNamespace(graph_id=graph_id, version=version, spec={"intents": [{"id": intent}]})
    return cast(PublishedGraph, row)


ROWS = (
    _row("emergency", 1, "DATA_CENTRE_EMERGENCY"),
    _row("report_fire", 2, "DATA_CENTRE_EMERGENCY"),
    _row("usage_and_cost", 1, "USAGE_AND_COST"),
)


def _settings() -> Settings:
    return harness_settings(HarnessConfig(graph_under_test=str(Path("x"))))


def test_a_graph_with_the_pinned_graphs_intent_takes_its_place() -> None:
    settings, active = take_over_special(
        _settings(),
        ROWS,
        {"emergency": 1, "report_fire": 2},
        "report_fire",
        2,
    )
    assert settings.conversation.emergency_graph == "report_fire@2"
    assert settings.conversation.handoff_graph == "handoff@1"
    assert active == {"report_fire": 2}


def test_an_unrelated_graph_changes_nothing() -> None:
    settings = _settings()
    assert replaced_special(settings, ROWS, "usage_and_cost", 1) == {}
    changed, active = take_over_special(settings, ROWS, {"emergency": 1}, "usage_and_cost", 1)
    assert changed is settings
    assert active == {"emergency": 1}
