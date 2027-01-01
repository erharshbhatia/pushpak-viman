"""`turn.understanding` in both shapes: part 3's version 2 and the older binding record."""

from uuid import uuid4

from engine.conversation.plan import Deliver, Plan
from engine.conversation.reading import Reading
from engine.conversation.understanding import TurnUnderstanding, parse_understanding
from engine.domain.values import JsonValue


def test_version_2_round_trips_with_rule_action_and_language() -> None:
    run = uuid4()
    record = TurnUnderstanding(
        source="model",
        reading=Reading(language="hi"),
        model_calls=1,
        plan=Plan(rule="answer", action=Deliver(traversal_id=run, button="yes")),
        act="Deliver",
        replies=["r1"],
    )
    stored = record.stored()
    assert stored["version"] == 2
    assert stored["plan"] == {
        "rule": "answer",
        "action": {
            "kind": "Deliver",
            "traversal_id": str(run),
            "text": None,
            "button": "yes",
            "to_check": False,
        },
        "records": [],
        "language": None,
    }
    assert stored["reading"]["language"] == "hi"  # type: ignore[index, call-overload]
    assert parse_understanding(stored) == record


def test_a_part_2_binding_record_still_reads() -> None:
    legacy: dict[str, JsonValue] = {
        "layer": "AGENT",
        "act": "ANSWER",
        "target_traversal_id": "abc",
        "target_graph": "pay",
        "proposed": None,
        "policy_rule": "R3",
        "shortcut": None,
        "failure": None,
        "replies": ["r1", "r2"],
    }
    record = parse_understanding(legacy)
    assert record is not None
    assert (record.source, record.act, record.rule, record.target_graph, record.replies) == (
        "legacy",
        "ANSWER",
        "R3",
        "pay",
        ["r1", "r2"],
    )


def test_unreadable_or_absent_records_are_none() -> None:
    assert parse_understanding(None) is None
    assert parse_understanding({"version": 2, "source": "nonsense"}) is None
