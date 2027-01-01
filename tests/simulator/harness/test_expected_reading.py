"""`ScenarioReader`: a scenario's expected answer becomes a reading; other turns are read by
the production reader (no fake model)."""

from uuid import uuid4

from engine.conversation.reader import Read, ReadingRequest, Unread
from engine.conversation.reading import AnswerKind, Control, Reading, When
from engine.conversation.reading_input import (
    CustomerSummary,
    ObjectiveLine,
    QuestionLine,
    ReadingInput,
)
from simulator.harness.expected_reading import ScenarioReader, translate
from simulator.spec.script import ModelAnswer, ScenarioAct

OBJECTIVE = uuid4().hex


def request(*, question: bool, text: str = "hello") -> ReadingRequest:
    return ReadingRequest(
        tenant_id="t",
        conversation_id=uuid4(),
        turn_id=uuid4(),
        text=text,
        input=ReadingInput(
            question=QuestionLine(asked_for=OBJECTIVE, node_type="COLLECT", prompt="Account?")
            if question
            else None,
            objectives=(ObjectiveLine(id=OBJECTIVE, intent="PAY", title="Pay", status="ACTIVE"),),
            intents=(),
            recent=(),
            customer=CustomerSummary(),
            hazard_definition="danger",
        ),
    )


class Production:
    def __init__(self) -> None:
        self.calls = 0

    async def read(self, request: ReadingRequest) -> Read | Unread:
        self.calls += 1
        return Unread(attempts=())


def test_acts_translate_to_readings() -> None:
    yes = translate(
        ModelAnswer(act=ScenarioAct.ANSWER, slots={"answer": "Yes"}), request(question=True)
    )
    assert yes.answer is not None
    assert (yes.answer.kind, yes.answer.value) == (AnswerKind.CONFIRM, "yes")
    value = translate(ModelAnswer(act=ScenarioAct.ANSWER), request(question=True, text="1234"))
    assert value.answer is not None
    assert (value.answer.kind, value.answer.value) == (AnswerKind.VALUE, "1234")
    status = translate(ModelAnswer(act=ScenarioAct.ANSWER), request(question=False))
    assert [(r.intent, r.refers_to) for r in status.requests] == [("PAY", OBJECTIVE)]
    new = translate(ModelAnswer(act=ScenarioAct.NEW_INTENT, intent="USAGE"), request(question=True))
    assert [(r.intent, r.when) for r in new.requests] == [("USAGE", When.NOW)]
    assert (
        translate(ModelAnswer(act=ScenarioAct.CANCEL), request(question=True)).control
        is Control.STOP
    )
    assert translate(ModelAnswer(act=ScenarioAct.SMALL_TALK), request(question=True)) == Reading()


async def test_an_expected_answer_is_used_once_then_the_production_reader_reads() -> None:
    production = Production()
    reader = ScenarioReader(production=production)
    reader.expected = ModelAnswer(reading=Reading(hazard=True))
    first = await reader.read(request(question=True))
    assert isinstance(first, Read)
    assert first.reading.hazard
    assert first.model_calls == 0
    assert isinstance(await reader.read(request(question=True)), Unread)
    assert production.calls == 1
