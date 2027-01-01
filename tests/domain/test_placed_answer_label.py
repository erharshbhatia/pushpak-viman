"""A placed answer keeps a masked label for logs, no customer line; entries stored
before the change (with `line`, no `label`) still parse and are used."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from engine.domain.placement import (
    NOT_ASKED,
    PLACED_KEY,
    OfferedRef,
    PlacedAnswer,
    offered_ref,
    placed_answers,
    without_offered,
)
from engine.domain.values import JsonValue
from engine.nodes.prefill import PrefillOutcome

AT = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)


def test_a_placed_answer_round_trips_with_its_label() -> None:
    answer = PlacedAnswer(
        key="g/ask_ref",
        value="5678",
        observed_at=AT,
        max_age=timedelta(hours=1),
        label="••••5678",
    )
    stored = answer.as_json()
    assert "line" not in stored
    found = placed_answers({PLACED_KEY: {"g/ask_ref": stored}})
    assert found["g/ask_ref"].label == "••••5678"
    assert found["g/ask_ref"].value == "5678"


def test_an_entry_stored_before_the_label_still_parses() -> None:
    old: dict[str, JsonValue] = {
        "value": "PREVIOUS",
        "at": AT.isoformat(),
        "max_age_s": 3600,
        "line": "Using: Previous Invoice.",  # the old customer line, now ignored
        "confirm": None,
        "jump": False,
        "turn": None,
    }
    found = placed_answers({PLACED_KEY: {"g/pick": old}})
    assert found["g/pick"].value == "PREVIOUS"
    assert found["g/pick"].label == ""


def test_a_value_given_earlier_keeps_its_mark_and_an_older_entry_has_none() -> None:
    given = PlacedAnswer(
        key="g/ask_ref", value="5678", observed_at=AT, max_age=timedelta(hours=1), given=True
    )
    stored = given.as_json()
    older = {k: v for k, v in stored.items() if k != "given"}
    found = placed_answers({PLACED_KEY: {"g/ask_ref": stored, "g/other": older}})
    assert found["g/ask_ref"].given is True
    assert found["g/other"].given is False


def _answer(key: str, value: str, *, given: bool) -> PlacedAnswer:
    return PlacedAnswer(
        key=key, value=value, observed_at=AT, max_age=timedelta(hours=1), given=given
    )


def test_a_value_given_earlier_is_offered_once_in_a_run() -> None:
    """Once the offer under one key was answered, the same value given earlier
    is not offered under another; an answer placed from the message and other values stay."""
    placed = {
        "g/first": _answer("g/first", "5678", given=True),
        "h/another": _answer("h/another", "5678", given=True),
        "h/typed": _answer("h/typed", "5678", given=False),
        "h/else": _answer("h/else", "9999", given=True),
    }
    visit: dict[str, JsonValue] = {
        "audit": {"prefilled": {"origin": "PLACEMENT", "ref": "g/first", "outcome": "kept"}}
    }
    carried: dict[str, JsonValue] = {
        "audit": {"prefilled": {"origin": "READING", "ref": "t", "outcome": "kept"}}
    }
    refused: dict[str, JsonValue] = {
        "audit": {"prefilled": {"origin": "PLACEMENT", "ref": "g/first", "outcome": "refused"}}
    }
    assert PrefillOutcome.REFUSED.value == NOT_ASKED
    assert offered_ref(refused) is None
    assert offered_ref(visit) == OfferedRef(key="g/first")
    assert offered_ref(carried) is None
    assert offered_ref({}) is None
    assert sorted(without_offered(placed, [OfferedRef(key="g/first")])) == ["h/else", "h/typed"]
    assert without_offered(placed, [OfferedRef(key="unknown")]) is placed


def test_a_question_given_another_value_later_holds_another_answer() -> None:
    """The visit records the label of the answer it asked about. Another value kept for that
    question later was never offered: it stays on offer. The same value kept again (a
    return places it afresh, at a new time and for a new message) is still hidden."""
    asked = replace(_answer("g/first", "5678", given=True), label="••78", turn="t1")
    visit: dict[str, JsonValue] = {
        "audit": {
            "prefilled": {
                "origin": "PLACEMENT",
                "ref": "g/first",
                "outcome": "changed",
                "label": "••78",
            }
        }
    }
    ref = offered_ref(visit)
    assert ref == OfferedRef(key="g/first", label="••78")
    newer = replace(_answer("g/first", "9999", given=True), label="••99", turn="t2")
    again = replace(asked, observed_at=AT + timedelta(minutes=5), turn="t2")
    assert without_offered({"g/first": asked}, [ref]) == {}
    assert without_offered({"g/first": newer}, [ref]) == {"g/first": newer}
    assert without_offered({"g/first": again}, [ref]) == {}
