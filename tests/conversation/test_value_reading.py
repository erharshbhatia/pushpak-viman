"""The value reading: the pure candidate scanner and code's decision
over the model's closed-choice answers."""

import pytest

from engine.conversation.value_reading import (
    Candidate,
    ValueAnswer,
    ValueInput,
    ValueReading,
    candidates,
    decided,
    render_input,
    value_inputs,
)
from engine.graph.analysis.question_map import MapQuestion
from engine.graph.compiled import GraphRef

MOBILE = ValueInput("mobile", ("g/s#mobile",), "string", r"^[2-9][0-9]{9}$", pii=True)
REF = ValueInput("ref", ("g/s#ref",), "string", r"^[0-9]{10}$", describe="a reference")
ID = ValueInput("account", ("g/s#account",), "string", r"^[0-9]{8}$", pii=True)
AMOUNT = ValueInput("amount", ("g/s#amount",), "int", r"^[0-9]{2,6}$")


@pytest.mark.parametrize(
    ("text", "inputs", "expected"),
    [
        ("hello there", (MOBILE,), []),
        ("credits for 5550000002", (MOBILE,), [("5550000002", "5550000002", ("mobile",))]),
        ("credits for 5550000002.", (MOBILE,), [("5550000002", "5550000002", ("mobile",))]),
        ("call +44 55500 00002", (MOBILE,), [("55500 00002", "5550000002", ("mobile",))]),
        ("no 555-000-0002 please", (MOBILE,), [("555-000-0002", "5550000002", ("mobile",))]),
        ("id 10000002", (MOBILE, ID), [("10000002", "10000002", ("account",))]),
        ("5550000002", (MOBILE, REF), [("5550000002", "5550000002", ("mobile", "ref"))]),
        (
            "pay 500 for 10000002",
            (AMOUNT, ID),
            [("500", "500", ("amount",)), ("10000002", "10000002", ("account",))],
        ),
        ("1 2 3 4 5 6 7 8 9", (MOBILE,), []),
    ],
)
def test_candidates(
    text: str, inputs: tuple[ValueInput, ...], expected: list[tuple[str, str, tuple[str, ...]]]
) -> None:
    found = candidates(text, inputs)
    assert [(c.words, c.value, tuple(i.name for i in c.inputs)) for c in found] == expected
    assert [c.id for c in found] == [f"c{n}" for n in range(1, len(found) + 1)]


def test_a_bad_pattern_fits_nothing() -> None:
    broken = ValueInput("x", ("g/s#x",), "string", "([")
    assert candidates("abc 123", (broken,)) == ()


def _c(cid: str, value: str, *inputs: ValueInput) -> Candidate:
    return Candidate(cid, 0, len(value), value, value, inputs)


def _read(*answers: tuple[str, str, str]) -> ValueReading:
    return ValueReading(answers=[ValueAnswer(candidate=c, input=i, quote=q) for c, i, q in answers])


TEXT = "my number 5550000002 and 5550000003"
C1 = _c("c1", "5550000002", MOBILE, REF)
C2 = _c("c2", "5550000003", MOBILE, REF)


@pytest.mark.parametrize(
    ("answers", "kept", "dropped"),
    [
        ((("c1", "mobile", "5550000002"),), [("mobile", "5550000002")], []),
        ((("c1", "ref", "number 5550000002"),), [("ref", "5550000002")], []),
        ((("c1", "none", "5550000002"),), [], ["c1:none"]),
        ((("c1", "unclear", "5550000002"),), [], ["c1:unclear"]),
        ((("c1", "account", "5550000002"),), [], ["c1:unfit"]),
        ((("c1", "mobile", "5559999999"),), [], ["c1:quote"]),
        ((("c9", "mobile", "5550000002"),), [], ["c9:unknown"]),
        (
            (("c1", "mobile", "5550000002"), ("c1", "ref", "5550000002")),
            [("mobile", "5550000002")],
            ["c1:duplicate"],
        ),
        (
            (("c1", "mobile", "5550000002"), ("c2", "mobile", "5550000003")),
            [],
            ["mobile:conflict"],
        ),
        (
            (("c1", "mobile", "5550000002"), ("c2", "ref", "5550000003")),
            [("mobile", "5550000002"), ("ref", "5550000003")],
            [],
        ),
    ],
)
def test_decided(
    answers: tuple[tuple[str, str, str], ...],
    kept: list[tuple[str, str]],
    dropped: list[str],
) -> None:
    got, refused = decided(TEXT, (C1, C2), _read(*answers))
    assert [(v.input.name, v.value) for v in got] == kept
    assert refused == dropped


def test_a_value_its_pattern_refuses_is_dropped() -> None:
    odd = Candidate("c1", 0, 3, "123", "123", (MOBILE,))
    got, refused = decided("123", (odd,), _read(("c1", "mobile", "123")))
    assert got == []
    assert refused == ["c1:pattern"]


def test_every_value_label_is_masked() -> None:
    """The label goes to logs and the audit only, so every value is masked."""
    got, _ = decided(TEXT, (C1,), _read(("c1", "mobile", "5550000002")))
    assert got[0].label == "••••0002"
    got, _ = decided(TEXT, (C1,), _read(("c1", "ref", "5550000002")))
    assert got[0].label == "••••0002"


def test_the_model_sees_only_the_inputs_each_candidate_fits() -> None:
    rendered = render_input("x", (_c("c1", "500", AMOUNT), _c("c2", "5550000002", REF)))
    assert '"holds": "a reference"' in rendered
    assert rendered.count('"name"') == 2
    assert "pattern" not in rendered


def test_value_inputs_group_entries_of_one_slot() -> None:
    ref = GraphRef("g", 1)

    def entry(key: str, slot: str, pattern: str | None) -> MapQuestion:
        return MapQuestion(
            key=key,
            graph=ref,
            node_id="s",
            node_type="SET",
            prompt="",
            slot_type="string",
            slot_pattern=pattern,
            slot=slot,
        )

    found = value_inputs(
        [entry("g/a#m", "m", "x"), entry("g/b#m", "m", "x"), entry("g/c#n", "n", None)]
    )
    assert [(i.name, i.keys) for i in found] == [("m", ("g/a#m", "g/b#m"))]


def test_nested_spans_keep_the_longest_with_each_inputs_own_value() -> None:
    """The longest span fitting any input is the one candidate; an input
    only a smaller span inside it fits keeps that span's value."""
    digits = ValueInput("digits", ("g/s#digits",), "string", r"^[0-9]+$")
    (found,) = candidates("call +44 55500 00002 now", (MOBILE, digits))
    assert found.words == "44 55500 00002"
    assert {i.name: found.value_for(i) for i in found.inputs} == {
        "digits": "445550000002",
        "mobile": "5550000002",
    }
    got, _ = decided("call +44 55500 00002 now", (found,), _read(("c1", "mobile", "55500 00002")))
    assert [(v.input.name, v.value) for v in got] == [("mobile", "5550000002")]
