"""Form before meaning: what is matched in code and skips the model.

A tapped button (a graph `ButtonPayload` or a conversation payload), the number of an option
shown, or the exact label of an option shown (case, spacing and punctuation ignored). Nothing
else is matched by words: "yes please" or "haan" are read by the model. A button id that is
not one of our payloads is a channel sending typed text as the reply id: it is text.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from engine.conversation.payloads import ConversationPayload, PayloadKind
from engine.domain.outcome import ChoiceOption, NeedInput
from engine.domain.traversal import TraversalId
from engine.domain.turn import Turn
from engine.response.composer_types import ButtonPayload

MAX_FORM_CHARS = 200

_PUNCTUATION = re.compile(r"[^\w\s]+")


class FormKind(StrEnum):
    LANGUAGE = "language"
    """A language request already handled by the trusted voice channel."""
    HAZARD = "hazard"
    BUTTON = "button"
    """A graph button: traversal, node and option."""
    OPTION = "option"
    """The number or exact label of an option of the pending question, typed."""
    INTENT = "intent"
    TOPIC = "topic"
    ANSWER = "answer"
    """The yes/no button of the conversation's own question."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PendingQuestion:
    """The question a reply would answer: the active run's (`traversal_id` set) or the
    conversation's own (`traversal_id` None)."""

    question: NeedInput
    traversal_id: TraversalId | None = None
    numbered: bool = True
    """An option may be given by its number. False for a confirmation that gates a write: a
    bare digit (an answer to another question, a count) never consents to a write."""


@dataclass(frozen=True, slots=True, kw_only=True)
class FormMatch:
    kind: FormKind
    traversal_id: TraversalId | None = None
    node_id: str | None = None
    option_id: str | None = None
    argument: str | None = None
    """The intent id (INTENT), or the objective id (TOPIC, ANSWER)."""
    accept: bool = False
    """ANSWER: the "yes" button."""

    @property
    def objective(self) -> UUID | None:
        try:
            return UUID(hex=self.argument) if self.argument is not None else None
        except ValueError:
            return None


def typed_text(turn: Turn) -> str | None:
    """What a customer typed: the text, or a button id that is none of our payloads."""
    if turn.text:
        return turn.text
    button = turn.button
    if button is None or ButtonPayload.decode(button) or ConversationPayload.decode(button):
        return None
    return button


def match_form(turn: Turn, pending: PendingQuestion | None) -> FormMatch | None:
    if turn.button is not None:
        payload = ButtonPayload.decode(turn.button)
        if payload is not None:
            return FormMatch(
                kind=FormKind.BUTTON,
                traversal_id=payload.traversal,
                node_id=payload.node_id,
                option_id=payload.option_id,
            )
        conversation = ConversationPayload.decode(turn.button)
        if conversation is not None:
            return _conversation(conversation)
    text = typed_text(turn)
    if not text or len(text) > MAX_FORM_CHARS or pending is None:
        return None
    option = pick_option(text, pending.question.options, numbered=pending.numbered)
    if option is None:
        return None
    return FormMatch(
        kind=FormKind.OPTION,
        traversal_id=pending.traversal_id,
        node_id=pending.question.node_id,
        option_id=option,
    )


def pick_option(text: str, options: Sequence[ChoiceOption], *, numbered: bool = True) -> str | None:
    """The option `text` names by its number (1-based, when `numbered`) or its exact label;
    ids and synonyms are not matched."""
    said = _plain(text)
    if not said or not options:
        return None
    if said.isdigit():
        if not numbered:
            return None
        number = int(said)
        return options[number - 1].id if 1 <= number <= len(options) else None
    return next((o.id for o in options if said == _plain(o.label)), None)


def _conversation(payload: ConversationPayload) -> FormMatch:
    match payload.kind:
        case PayloadKind.HAZARD:
            return FormMatch(kind=FormKind.HAZARD)
        case PayloadKind.INTENT:
            return FormMatch(kind=FormKind.INTENT, argument=payload.argument)
        case PayloadKind.TOPIC:
            return FormMatch(kind=FormKind.TOPIC, argument=payload.argument)
        case PayloadKind.CONTINUE | PayloadKind.LEAVE:
            return FormMatch(
                kind=FormKind.ANSWER,
                argument=payload.argument,
                accept=payload.kind is PayloadKind.CONTINUE,
            )


def _plain(text: str) -> str:
    return " ".join(_PUNCTUATION.sub(" ", text.casefold()).split())
