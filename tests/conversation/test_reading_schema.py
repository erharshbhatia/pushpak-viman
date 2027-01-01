"""The reading's schema for one call and the check of its ids (pure)."""

from engine.conversation.reading import (
    Another,
    Answer,
    AnswerKind,
    Change,
    Missing,
    Reading,
    Refusal,
    Request,
)
from engine.conversation.reading_input import (
    CustomerSummary,
    ObjectiveLine,
    QuestionLine,
    ReadingInput,
)
from engine.conversation.reading_schema import (
    ReadingIds,
    correction,
    declared_schema,
    unknown_ids,
)
from engine.domain.outcome import ChoiceOption
from engine.models.agent_run import inline_schema_refs
from engine.routing.catalog import IntentEntry

OBJECTIVE = "0" * 32


def entry(intent: str) -> IntentEntry:
    return IntentEntry(
        intent=intent, description=intent, graph=f"{intent}@1", graph_id=intent, title=intent
    )


def context(*, node_type: str = "CHOOSE", options: tuple[str, ...] = ("A", "B")) -> ReadingInput:
    return ReadingInput(
        question=QuestionLine(
            asked_for="g/q",
            node_type=node_type,
            prompt="?",
            options=tuple(ChoiceOption(id=o, label=o) for o in options),
        ),
        objectives=(ObjectiveLine(id=OBJECTIVE, intent="VIEW", title="View", status="ACTIVE"),),
        intents=(entry("VIEW"), entry("PAY")),
        recent=(),
        customer=CustomerSummary(),
        hazard_definition="danger",
    )


def test_the_model_must_always_give_the_language() -> None:
    """Left optional, it was blank for about one message in four."""
    schema = declared_schema(ReadingIds.of(context()))
    assert "language" in schema["required"]
    assert schema["properties"]["language"]["type"] == "string"
    assert "und" in schema["properties"]["language"]["description"]


def test_ids_come_from_the_call_context() -> None:
    ids = ReadingIds.of(context())
    assert ids.intents == ("VIEW", "PAY")
    assert ids.objectives == {OBJECTIVE}
    assert ids.options == {"A", "B"}
    assert ReadingIds.of(context(node_type="CONFIRM", options=("yes", "no"))).options == set()


def test_the_declared_schema_limits_intent_and_missing_for_to_the_catalog_and_other() -> None:
    schema = inline_schema_refs(declared_schema(ReadingIds.of(context())))
    request = schema["properties"]["requests"]["items"]["properties"]
    missing = schema["properties"]["missing"]["items"]["properties"]
    assert request["intent"]["enum"] == ["VIEW", "PAY", "other"]
    assert missing["for"]["enum"] == ["VIEW", "PAY", "other"]


def test_the_declared_schema_does_not_change_the_reading_type() -> None:
    before = Reading.model_json_schema(by_alias=True)
    declared_schema(ReadingIds.of(context()))
    assert Reading.model_json_schema(by_alias=True) == before


def test_listed_ids_and_other_are_known() -> None:
    reading = Reading(
        requests=[
            Request(intent="VIEW", refers_to=OBJECTIVE, confidence=1.0),
            Request(intent="other", confidence=0.9),
        ],
        missing=[Missing(for_="other", what="x")],
        changes=[Change(objective=OBJECTIVE, set={})],
        refuses=[Refusal(objective=OBJECTIVE, quote="no")],
        answer=Answer(kind=AnswerKind.CHOICE, value="A", whole_message=True, confidence=1.0),
    )
    ids = ReadingIds.of(context())
    assert unknown_ids(reading, ids) == ()
    assert correction(unknown_ids(reading, ids)) is None


def test_every_unlisted_id_is_flagged() -> None:
    reading = Reading(
        requests=[Request(intent="VIEW_VIEW", refers_to="f" * 32, confidence=1.0)],
        missing=[Missing(for_="NOPE", what="x")],
        changes=[Change(objective="e" * 32, set={})],
        refuses=[Refusal(objective="d" * 32, quote="no")],
        answer=Answer(kind=AnswerKind.CHOICE, value="C", whole_message=True, confidence=1.0),
    )
    found = unknown_ids(reading, ReadingIds.of(context()))
    assert found == (
        "requests.intent = VIEW_VIEW",
        f"requests.refers_to = {'f' * 32}",
        "missing.for = NOPE",
        f"changes.objective = {'e' * 32}",
        f"refuses.objective = {'d' * 32}",
        "answer.value = C",
    )
    message = correction(found)
    assert message is not None
    assert "VIEW_VIEW" in message


def test_a_confirmation_or_free_value_answer_is_not_an_option_id() -> None:
    confirm = Reading(
        answer=Answer(kind=AnswerKind.CONFIRM, value="yes", whole_message=True, confidence=1.0)
    )
    value = Reading(
        answer=Answer(kind=AnswerKind.VALUE, value="123", whole_message=True, confidence=1.0)
    )
    ids = ReadingIds.of(context())
    assert unknown_ids(confirm, ids) == ()
    assert unknown_ids(value, ids) == ()


def test_another_must_name_a_listed_objective() -> None:
    listed = Reading(
        requests=[
            Request(
                intent="VIEW",
                confidence=1.0,
                another=Another(objective=OBJECTIVE, quote="other account"),
            )
        ]
    )
    unlisted = Reading(
        requests=[
            Request(intent="VIEW", confidence=1.0, another=Another(objective="x", quote="other"))
        ]
    )
    ids = ReadingIds.of(context())
    assert unknown_ids(listed, ids) == ()
    assert unknown_ids(unlisted, ids) == ("requests.another.objective = x",)


def test_excludes_must_be_offered_options() -> None:
    answer = Answer(
        kind=AnswerKind.CHOICE,
        value="A",
        whole_message=True,
        quote="not b",
        excludes=["B", "Z"],
        confidence=1.0,
    )
    found = unknown_ids(Reading(answer=answer), ReadingIds.of(context()))
    assert found == ("answer.excludes = Z",)
