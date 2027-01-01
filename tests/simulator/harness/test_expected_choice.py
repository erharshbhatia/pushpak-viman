"""Scripted option checks stay scoped to their reading; unscripted checks stay real."""

from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest

from engine.conversation.choice_check import CheckedChoice, ChoiceRequest
from engine.conversation.reader import Read, ReadingRequest, Unread
from engine.conversation.reading import Answer, AnswerKind, Reading
from engine.conversation.reading_input import CustomerSummary, QuestionLine, ReadingInput
from engine.domain.outcome import ChoiceOption
from simulator.harness import HarnessConfig, open_harness
from simulator.harness.engine import harness_settings
from simulator.harness.expected_choice import ScenarioChoiceCheck
from simulator.harness.expected_reading import ScenarioReader
from simulator.spec.scenario import Scenario
from simulator.spec.script import ModelAnswer, ScenarioAct, TypedText


class ProductionCheck:
    def __init__(self) -> None:
        self.requests: list[ChoiceRequest] = []

    async def check(self, request: ChoiceRequest) -> CheckedChoice:
        self.requests.append(request)
        return CheckedChoice(chosen=False, verdict=None)


class ProductionReader:
    async def read(self, request: ReadingRequest) -> Read | Unread:
        return Unread(attempts=())


def source() -> ReadingRequest:
    return ReadingRequest(
        tenant_id="t",
        conversation_id=UUID(int=1),
        turn_id=UUID(int=2),
        text="I want to pay my cloud invoice by card",
        input=ReadingInput(
            question=QuestionLine(
                asked_for="objective",
                node_type="CHOOSE",
                prompt="Why do you want to visit?",
                options=(
                    ChoiceOption(id="CARD", label="Pay by card"),
                    ChoiceOption(id="NEW", label="Open an account"),
                ),
            ),
            objectives=(),
            intents=(),
            recent=(),
            customer=CustomerSummary(),
            hazard_definition="danger",
        ),
    )


def choice_request(read: ReadingRequest) -> ChoiceRequest:
    question = read.input.question
    assert question is not None
    return ChoiceRequest(
        tenant_id=read.tenant_id,
        conversation_id=read.conversation_id,
        turn_id=read.turn_id,
        text=read.text,
        question=question.prompt,
        options=tuple(o.label for o in question.options),
        option=question.options[0].label,
    )


def choice_reading(*, confidence: float = 1.0, value: str = "CARD") -> Reading:
    return Reading(
        answer=Answer(
            kind=AnswerKind.CHOICE, value=value, whole_message=True, confidence=confidence
        )
    )


async def test_consuming_a_scripted_option_also_supplies_its_check() -> None:
    production = ProductionCheck()
    checker = ScenarioChoiceCheck(production=production)
    reader = ScenarioReader(production=ProductionReader(), choice_check=checker)
    reader.expected = ModelAnswer(act=ScenarioAct.ANSWER, slots={"option": "CARD"})
    request = source()

    read = await reader.read(request)
    checked = await checker.check(choice_request(request))

    assert isinstance(read, Read)
    assert read.model_calls == checked.model_calls == 0
    assert checked.chosen
    assert production.requests == []


@pytest.mark.parametrize(
    "changed",
    [
        replace(choice_request(source()), tenant_id="other"),
        replace(choice_request(source()), conversation_id=UUID(int=3)),
        replace(choice_request(source()), turn_id=UUID(int=4)),
        replace(choice_request(source()), text="another message"),
        replace(choice_request(source()), question="another question"),
        replace(choice_request(source()), options=("Pay by card", "Something else")),
        replace(choice_request(source()), option="Open an account"),
    ],
)
async def test_a_scripted_choice_cannot_confirm_a_different_request(
    changed: ChoiceRequest,
) -> None:
    production = ProductionCheck()
    checker = ScenarioChoiceCheck(production=production)
    request = source()
    checker.expect(request, choice_reading())

    checked = await checker.check(changed)

    assert not checked.chosen
    assert checked.model_calls == 0
    assert production.requests == []


@pytest.mark.parametrize(("confidence", "chosen"), [(0.79, False), (0.8, True)])
async def test_the_scripted_confidence_must_meet_the_choice_floor(
    confidence: float, chosen: bool
) -> None:
    checker = ScenarioChoiceCheck(production=ProductionCheck())
    request = source()
    checker.expect(request, choice_reading(confidence=confidence))

    checked = await checker.check(choice_request(request))

    assert checked.chosen is chosen


async def test_a_choice_missing_from_the_question_cannot_be_confirmed() -> None:
    checker = ScenarioChoiceCheck(production=ProductionCheck())
    request = source()
    checker.expect(request, choice_reading(value="MISSING"))

    assert not (await checker.check(choice_request(request))).chosen


async def test_the_script_is_consumed_once_then_production_checks() -> None:
    production = ProductionCheck()
    checker = ScenarioChoiceCheck(production=production)
    request = source()
    checker.expect(request, choice_reading())

    assert (await checker.check(choice_request(request))).chosen
    checked = await checker.check(choice_request(request))

    assert not checked.chosen
    assert checked.verdict is None
    assert production.requests == [choice_request(request)]


async def test_clearing_an_unused_reading_also_clears_its_choice_check() -> None:
    production = ProductionCheck()
    checker = ScenarioChoiceCheck(production=production)
    reader = ScenarioReader(production=ProductionReader(), choice_check=checker)
    reader.expected = ModelAnswer(reading=choice_reading())
    request = source()
    await reader.read(request)

    reader.clear_expected()
    checked = await checker.check(choice_request(request))

    assert not checked.chosen
    assert checked.verdict is None
    assert production.requests == [choice_request(request)]


class SendFailed(RuntimeError):
    pass


@pytest.mark.parametrize(("consumed", "fails"), [(False, False), (True, False), (True, True)])
async def test_the_driver_discards_unused_script_input_even_when_a_send_fails(
    monkeypatch: pytest.MonkeyPatch, *, consumed: bool, fails: bool
) -> None:
    config = HarnessConfig(
        graphs_dir=Path(__file__).parent / "answer_graphs", graph_under_test="sim_pick"
    )
    settings = harness_settings(config)
    settings = settings.model_copy(
        update={"models": settings.models.model_copy(update={"google_api_key": None})}
    )
    monkeypatch.setattr("simulator.harness.engine.harness_settings", lambda _: settings)
    scenario = Scenario.model_validate(
        {"id": "CLEANUP", "title": "Discard unused scripted input", "script": [{"user": "hi"}]}
    )
    async with open_harness(config) as harness:
        assert await harness.driver.start_scenario(scenario) is None
        reader = harness.driver.world.reader
        assert reader is not None
        checker = reader.choice_check
        assert checker is not None
        production = ProductionCheck()
        checker.production = production
        request = source()

        async def send(*, text: str | None = None, button: str | None = None) -> None:
            if consumed:
                await reader.read(request)
            if fails:
                raise SendFailed

        monkeypatch.setattr(harness.driver.world, "send", send)
        message = TypedText(text=request.text, model=ModelAnswer(reading=choice_reading()))
        if fails:
            with pytest.raises(SendFailed):
                await harness.driver.send_user(message)
        else:
            assert await harness.driver.send_user(message) is None
        assert reader.expected is None
        assert not (await checker.check(choice_request(request))).chosen
        assert production.requests == [choice_request(request)]
