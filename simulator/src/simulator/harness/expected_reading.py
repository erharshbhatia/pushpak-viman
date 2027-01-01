"""Scenario turns whose model reading the scenario gives (`user: {text, model}`).

`ScenarioReader` is the production `Reader` with one difference: for a turn the scenario gave
an expected answer, the reading is built from it instead of calling the model. Form match, the
word screen and the rules run exactly as in production; every other typed turn goes to the
real reader (Gemini). This is a constructed reading, not a fake model, the same way
the conversation tests read.

The scenario's older `model: {act, intent, slots}` form is translated to a reading against
what the model would have been shown (the pending question and the objectives).
"""

from dataclasses import dataclass

from engine.conversation.reader import Attempt, Read, Reader, ReadingRequest, Unread
from engine.conversation.reading import (
    Answer,
    AnswerKind,
    Control,
    Reading,
    Request,
    When,
)
from engine.conversation.reading_input import ObjectiveLine, ReadingInput
from simulator.harness.expected_choice import ScenarioChoiceCheck
from simulator.spec.script import ModelAnswer, ScenarioAct

CONSTRUCTED = "scenario"
"""`Attempt.model_id` of a constructed reading (no model was called)."""
SURE = 1.0
CONFIRM_SLOTS = ("answer", "confirm")
CHOICE_SLOTS = ("option", "choice")


@dataclass
class ScenarioReader:
    production: Reader
    choice_check: ScenarioChoiceCheck | None = None
    expected: ModelAnswer | None = None
    """The answer for the next typed turn the model would read (set by the driver, used once)."""
    pressing: bool = False
    """A press is being sent: the label read of R2l is scripted as an
    empty reading, so a press stays a press and a scenario makes no unscripted model call."""

    async def read(self, request: ReadingRequest) -> Read | Unread:
        if self.choice_check is not None:
            self.choice_check.clear()
        answer, self.expected = self.expected, None
        if answer is None and self.pressing:
            attempt = Attempt(model_id=CONSTRUCTED, position=0, ms=0, model_calls=0)
            return Read(reading=Reading(), attempts=(attempt,))
        if answer is None:
            return await self.production.read(request)
        reading = answer.reading if answer.reading is not None else translate(answer, request)
        if self.choice_check is not None:
            self.choice_check.expect(request, reading)
        attempt = Attempt(model_id=CONSTRUCTED, position=0, ms=0, model_calls=0)
        return Read(reading=reading, attempts=(attempt,))

    def clear_expected(self) -> None:
        """A send cannot leave a scripted reading or choice check for a later turn."""
        self.expected = None
        if self.choice_check is not None:
            self.choice_check.clear()


def translate(answer: ModelAnswer, request: ReadingRequest) -> Reading:
    """The older act form as a reading (the act decided one thing; a reading has fields)."""
    shown = request.input
    match answer.act:
        case ScenarioAct.ANSWER | ScenarioAct.CORRECTION:
            return _answer(answer, request.text, shown)
        case ScenarioAct.NEW_INTENT:
            intent = answer.intent or "other"
            return Reading(requests=[Request(intent=intent, when=When.NOW, confidence=SURE)])
        case ScenarioAct.RESUME:
            objective = _objective(shown, answer.intent, statuses=("PAUSED", "ACTIVE"))
            if objective is None or objective.intent is None:
                return Reading()
            request_ = Request(
                intent=objective.intent, refers_to=objective.id, when=When.NOW, confidence=SURE
            )
            return Reading(requests=[request_])
        case ScenarioAct.CANCEL:
            return Reading(control=Control.STOP)
        case ScenarioAct.HUMAN_REQUEST:
            return Reading(control=Control.HUMAN)
        case _:
            return Reading()


def _answer(answer: ModelAnswer, text: str, shown: ReadingInput) -> Reading:
    slots = answer.slots
    for name in CONFIRM_SLOTS:
        if name in slots:
            return _read(AnswerKind.CONFIRM, slots[name].strip().lower())
    for name in CHOICE_SLOTS:
        if name in slots:
            return _read(AnswerKind.CHOICE, slots[name])
    if slots:
        return _read(AnswerKind.VALUE, next(iter(slots.values())))
    question = shown.question
    if question is not None:
        return _read(AnswerKind.VALUE, text)
    # No question: the active objective's run waits; the message is about it (`wait_turn`).
    active = _objective(shown, None, statuses=("ACTIVE",))
    if active is None or active.intent is None:
        return Reading()
    return Reading(requests=[Request(intent=active.intent, refers_to=active.id, confidence=SURE)])


def _read(kind: AnswerKind, value: str) -> Reading:
    return Reading(answer=Answer(kind=kind, value=value, whole_message=True, confidence=SURE))


def _objective(
    shown: ReadingInput, intent: str | None, *, statuses: tuple[str, ...]
) -> ObjectiveLine | None:
    lines = [o for o in shown.objectives if o.status in statuses]
    if intent is not None:
        lines = [o for o in lines if o.intent == intent]
    return lines[-1] if lines else None
