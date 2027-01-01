"""A scripted choice also supplies its check result, scoped to the question that was read.

Like `ScenarioReader`, this supplies constructed test input at a conversation port, never a
fake model adapter. An unscripted check uses the production checker.
"""

from dataclasses import dataclass, field

from engine.conversation.choice_check import (
    CheckedChoice,
    ChoiceCheck,
    ChoiceRequest,
    ChoiceVerdict,
)
from engine.conversation.reader import ReadingRequest
from engine.conversation.reading import Answer, AnswerKind, Reading


@dataclass
class ScenarioChoiceCheck:
    production: ChoiceCheck
    _expected: tuple[ReadingRequest, Answer] | None = field(default=None, init=False, repr=False)

    def expect(self, request: ReadingRequest, reading: Reading) -> None:
        """Arm one check only when the scenario explicitly supplied a choice reading."""
        self.clear()
        answer = reading.answer
        if answer is not None and answer.kind is AnswerKind.CHOICE:
            self._expected = (request, answer)

    def clear(self) -> None:
        """Discard unused input after the send, including form matches and failed sends."""
        self._expected = None

    async def check(self, request: ChoiceRequest) -> CheckedChoice:
        expected, self._expected = self._expected, None
        if expected is None:
            return await self.production.check(request)
        source, answer = expected
        question = source.input.question
        if question is None:
            return CheckedChoice(chosen=False, verdict=None)
        option = next((o.label for o in question.options if o.id == answer.value), None)
        matches = (
            source.tenant_id == request.tenant_id
            and source.conversation_id == request.conversation_id
            and source.turn_id == request.turn_id
            and source.text == request.text
            and question.prompt == request.question
            and tuple(o.label for o in question.options) == request.options
            and option is not None
            and option == request.option
        )
        verdict = ChoiceVerdict(
            speaks_of_question=matches,
            chooses_option=matches,
            confidence=answer.confidence,
        )
        return CheckedChoice(chosen=verdict.chosen, verdict=verdict)
