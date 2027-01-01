"""`tests.yaml` models (graph-format §12): every script entry kind, checks, and rejections."""

from datetime import timedelta

import pytest
from pydantic import ValidationError

from engine.domain.traversal import TraversalStatus
from simulator.spec import (
    AdvanceEntry,
    Attachment,
    ButtonPress,
    ContactEntry,
    CrashEntry,
    EventEntry,
    ExpectEntry,
    FaultEntry,
    Scenario,
    TestSuite,
    UserEntry,
)


def _scenario(*script: object, **extra: object) -> Scenario:
    return Scenario.model_validate({"id": "S1", "title": "t", "script": list(script), **extra})


def _errors(*script: object, **extra: object) -> list[str]:
    with pytest.raises(ValidationError) as caught:
        _scenario(*script, **extra)
    return [error["msg"] for error in caught.value.errors()]


@pytest.mark.parametrize("fixture", [{"ref": "stored"}, {"base": "packaged", "patch": {"x": 1}}])
@pytest.mark.parametrize("needs_data_change", [False, True])
def test_generated_metadata_and_fixture_round_trip(
    fixture: dict[str, object], needs_data_change: bool
) -> None:
    metadata: dict[str, object] = {"path_id": "abc", "criterion": "EDGES", "edges": ["a->b:next"]}
    if needs_data_change:
        metadata["data_change_edges"] = [0]
    scenario = _scenario({"advance": "30s"}, generated=metadata, fixture=fixture)
    dumped = scenario.model_dump(mode="json", by_alias=True)
    assert dumped["generated"] == metadata
    assert dumped["fixture"] == fixture
    assert Scenario.model_validate(dumped) == scenario


def test_user_entry_takes_text_button_or_attachment() -> None:
    scenario = _scenario(
        {"user": "I want to show my usage"},
        {"user": {"button": "yes"}},
        {"user": {"button": 2}},
        {"user": {"attachment": "photo_1"}},
    )

    assert list(scenario.script) == [
        UserEntry(user="I want to show my usage"),
        UserEntry(user=ButtonPress(button="yes")),
        UserEntry(user=ButtonPress(button="2")),
        UserEntry(user=Attachment(attachment="photo_1")),
    ]


def test_contact_entry_switches_conversation() -> None:
    (entry,) = _scenario(
        {"contact": {"channel": "CLI", "mobile": "5550100001", "new": True}}
    ).script

    assert isinstance(entry, ContactEntry)
    assert entry.contact.new is True
    assert entry.contact.mobile == "5550100001"


def test_event_entry_keeps_references_and_moves_extra_keys_to_payload() -> None:
    (entry,) = _scenario(
        {
            "event": {
                "source": "payment",
                "key": "$order.reference_id",
                "status": "PAID",
                "amount": "1240.00",
            }
        }
    ).script

    assert isinstance(entry, EventEntry)
    assert entry.event.key == "$order.reference_id"
    assert entry.event.payload == {"amount": "1240.00"}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("16m", timedelta(minutes=16)), ("1h30m", timedelta(minutes=90)), (90, timedelta(seconds=90))],
)
def test_advance_entry_parses_durations(value: object, expected: timedelta) -> None:
    (entry,) = _scenario({"advance": value}).script

    assert entry == AdvanceEntry(advance=expected)


def test_fault_and_crash_entries_parse() -> None:
    fault, crash = _scenario(
        {"fault": {"tool": "instances.restart", "kind": "timeout"}}, {"crash": "worker"}
    ).script

    assert isinstance(fault, FaultEntry)
    assert (fault.fault.tool, fault.fault.kind, fault.fault.times) == (
        "instances.restart",
        "timeout",
        1,
    )
    assert crash == CrashEntry(crash="worker")


def test_expect_entry_parses_every_check() -> None:
    (entry,) = _scenario(
        {
            "expect": {
                "cursor": "identify_account/confirm_one",
                "status": "WAITING_EVENT",
                "last_edge": "hint.order_status_hint",
                "says": ["₹1,240.00"],
                "never_says": ["Payment successful"],
                "ctx": {"ctx.order.status": "PENDING", "account.account_id": "AK-1001"},
                "binding": {"act": "RESUME", "target": "restart_gpu"},
            }
        }
    ).script

    assert isinstance(entry, ExpectEntry)
    expect = entry.expect
    assert expect.status is TraversalStatus.WAITING_EVENT
    assert expect.ctx == {"order.status": "PENDING", "account.account_id": "AK-1001"}
    assert expect.binding is not None
    assert expect.binding.act == "RESUME"


def test_assert_block_parses() -> None:
    scenario = _scenario(
        {"user": "hi"},
        **{
            "assert": {
                "outcome": "PAID",
                "visited": ["create_order", "await_payment"],
                "visit_count": {"create_order": 1},
                "tool_calls": {"instances.restart": 1},
                "decisions": {"payment_eligibility": "allow"},
                "created": {"tickets": 1},
            },
            "repeat": 3,
        },
    )

    assert scenario.assertion is not None
    assert scenario.assertion.created == {"tickets": 1}
    assert scenario.repeat == 3


def test_graph_format_example_parses() -> None:
    suite = TestSuite.model_validate(
        {
            "scenarios": [
                {
                    "id": "P1",
                    "title": "One account, one usage, pays by UPI",
                    "fixture": "healthy",
                    "contact": {"channel": "WEB", "mobile": "5550100001"},
                    "script": [
                        {"user": "I want to show my usage"},
                        {"expect": {"cursor": "identify_account/confirm_one"}},
                        {"user": {"button": "yes"}},
                        {"expect": {"cursor": "confirm_pay", "says": ["₹1,240.00"]}},
                        {"expect": {"status": "WAITING_EVENT", "cursor": "await_payment"}},
                        {
                            "event": {
                                "source": "order_status_hint",
                                "key": "$order.reference_id",
                                "status": "SUCCESS",
                            }
                        },
                        {
                            "expect": {
                                "never_says": ["Payment successful"],
                                "last_edge": "hint.order_status_hint",
                            }
                        },
                    ],
                    "assert": {
                        "outcome": "PAID",
                        "visited": ["create_order", "await_payment", "get_receipt"],
                        "visit_count": {"create_order": 1},
                        "tool_calls": {"instances.restart": 1},
                    },
                }
            ]
        }
    )

    assert suite.scenario("P1") is not None
    assert suite.scenario("P2") is None


def test_unknown_entry_kind_is_rejected_with_the_list_of_kinds() -> None:
    assert _errors({"usr": "hi"}) == [
        "a script entry is a mapping with exactly one of: "
        "user, contact, event, advance, fault, crash, expect"
    ]


def test_entry_with_two_kinds_is_rejected() -> None:
    assert "exactly one of" in _errors({"user": "hi", "advance": "1m"})[0]


def test_empty_expect_is_rejected() -> None:
    assert _errors({"expect": {}}) == [
        "Value error, expect needs at least one check (cursor, status, last_edge, …)"
    ]


def test_unknown_expect_key_is_rejected() -> None:
    assert _errors({"expect": {"cursr": "a"}}) == ["Extra inputs are not permitted"]


@pytest.mark.parametrize("value", ["soon", "0s", True])
def test_bad_advance_is_rejected(value: object) -> None:
    assert _errors({"advance": value})


def test_crash_other_than_worker_is_rejected() -> None:
    assert _errors({"crash": "database"})


def test_bad_cursor_and_status_are_rejected() -> None:
    assert _errors({"expect": {"cursor": "Identify Account"}})
    assert _errors({"expect": {"status": "SLEEPING"}})


def test_repeat_must_be_positive_and_script_non_empty() -> None:
    assert _errors({"user": "hi"}, repeat=0)
    with pytest.raises(ValidationError):
        Scenario.model_validate({"id": "S1", "title": "t", "script": []})


def test_duplicate_scenario_ids_are_rejected() -> None:
    scenario = {"id": "P1", "title": "t", "script": [{"user": "hi"}]}

    with pytest.raises(ValidationError, match="scenario id 'P1' is used twice"):
        TestSuite.model_validate({"scenarios": [scenario, scenario]})
