"""Conversation-level messages: menu, clarification, the conversation's own yes/no questions,
returns, wait status. Pure builders over `ConversationMessages` (config). Choices carry
conversation payloads (`engine.conversation.payloads`) or, for a re-asked question, the node's
`ButtonPayload`. A choice that starts an intent shows the intent's menu label, else its
graph's title.
"""

from collections.abc import Sequence
from uuid import UUID

from engine.conversation.lines import Goal, LineKind
from engine.conversation.messages import ConversationMessages
from engine.conversation.payloads import (
    HAZARD_PAYLOAD,
    PayloadKind,
    intent_payload,
    objective_payload,
)
from engine.conversation.views import OpenTraversal
from engine.domain.conversation import AskingKind, ConversationQuestion
from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage, Waiting
from engine.response.composer import question_message
from engine.response.composer_types import Choice, OutboundMessage
from engine.routing.catalog import IntentEntry

CONVERSATION_NODE = "conversation"
"""`NeedInput.node_id` of the conversation's own question (form match and the reading)."""
YES, NO = "yes", "no"


class Replies:
    def __init__(self, messages: ConversationMessages) -> None:
        self.text = messages

    def menu(self, intents: Sequence[IntentEntry], *, text: str | None = None) -> OutboundMessage:
        if not intents:
            return OutboundMessage(text=self.text.menu_empty)
        return OutboundMessage(
            text=text or self.text.menu,
            # A catalog that puts nothing on the menu (no intent declares a menu button) is
            # listed by its titles: there is no other name (`Router.menu`).
            choices=tuple(
                Choice(label=e.label or e.title, payload=intent_payload(e.intent)) for e in intents
            ),
            list_label="Topics",
        )

    def clarify(
        self, objectives: Sequence[tuple[UUID, str | None]], intents: Sequence[IntentEntry]
    ) -> OutboundMessage:
        """`objectives`: (objective id, choice label) of the open objectives to choose from.
        A topic or an intent without a label is not offered (no graph title as a
        button)."""
        choices = [
            Choice(label=label, payload=objective_payload(PayloadKind.TOPIC, objective))
            for objective, label in objectives
            if label
        ]
        choices += [
            Choice(label=e.label, payload=intent_payload(e.intent)) for e in intents if e.label
        ]
        return OutboundMessage(text=self.text.clarify, choices=tuple(choices), list_label="Topics")

    def question_text(self, asking: ConversationQuestion) -> str:
        """The words the question was asked with, else the plain line."""
        if asking.text:
            return asking.text
        match asking.kind:
            case AskingKind.REPEAT_OPEN:
                template = self.text.repeat_open
            case AskingKind.NEXT_UP if asking.run is not None:
                template = self.text.next_paused
            case AskingKind.NEXT_UP:
                template = self.text.next_queued
        return template

    def named_question(self, kind: LineKind, goal: Goal | None) -> str | None:
        """A next-up question's plain words when they name the request by its `about` phrase
        (kept on the question, so a re-ask shows them); None: the plain configured question."""
        if goal is None or not goal.phrase:
            return None
        return self.about_fallback(kind, goal)

    def about_fallback(
        self, kind: LineKind, goal: Goal | None, also: Sequence[Goal] = (), *, more: bool = False
    ) -> str | None:
        """The plain line of a line about another request: it names the one
        request it is about by the intent's authored `about` phrase when there is exactly one
        and it has one, else today's plain text. None: `kind` has no such line here."""
        text = self.text
        if kind is LineKind.START:
            if not also:
                line = text.starting
            elif len(also) == 1 and also[0].phrase:
                line = text.starting_also_about.format(about=also[0].phrase)
            else:
                line = text.starting_also
            return f"{line} {text.more_later}" if more else line
        plain, named = _ABOUT_LINES.get(kind, (None, None))
        if plain is None or named is None:
            return None
        phrase = goal.phrase if goal is not None and not also else None
        template: str = getattr(text, named if phrase else plain)
        return template.format(about=phrase) if phrase else template

    def conversation_question(self, asking: ConversationQuestion) -> NeedInput:
        """The conversation's own question as a `CONFIRM` (for form match and the reading)."""
        return NeedInput(
            node_id=CONVERSATION_NODE,
            node_type="CONFIRM",
            prompt=RenderedMessage(
                response_id=f"conversation.{asking.kind.value.lower()}",
                text=self.question_text(asking),
            ),
            options=(
                ChoiceOption(id=YES, label=self.text.yes_label),
                ChoiceOption(id=NO, label=self.text.no_label),
            ),
        )

    def ask(self, asking: ConversationQuestion) -> OutboundMessage:
        return OutboundMessage(
            text=self.question_text(asking),
            choices=(
                Choice(
                    label=self.text.yes_label,
                    payload=objective_payload(PayloadKind.CONTINUE, asking.objective),
                ),
                Choice(
                    label=self.text.no_label,
                    payload=objective_payload(PayloadKind.LEAVE, asking.objective),
                ),
            ),
        )

    def reprompt(self, traversal: OpenTraversal, *, back: bool) -> OutboundMessage:
        """Re-ask an open traversal's question, or say what it is waiting for."""
        prefix = self.text.back_to if back else None
        if traversal.pending is not None:
            return question_message(traversal.traversal_id, traversal.pending, prefix=prefix)
        status = self.waiting(traversal.wait_reason or "in progress")
        text = status if prefix is None else f"{prefix}\n{status}"
        return OutboundMessage(text=text)

    def with_emergency(self, message: OutboundMessage) -> OutboundMessage:
        """No model read the message; the customer can still report danger."""
        button = Choice(label=self.text.emergency_label, payload=HAZARD_PAYLOAD)
        return message.model_copy(update={"choices": (*message.choices, button)})

    def waiting(self, reason: str) -> str:
        return self.text.waiting_status.format(reason=reason)

    def waiting_outcome(self, outcome: Waiting) -> OutboundMessage:
        """The generic truthful status for a wait without a `turn` edge."""
        return OutboundMessage(text=self.waiting(outcome.reason))

    def plain(self, text: str) -> OutboundMessage:
        return OutboundMessage(text=text)


_ABOUT_LINES = {
    LineKind.NOTED: ("noted", "noted_about"),
    LineKind.ALREADY_NOTED: ("already_noted", "already_noted_about"),
    LineKind.NEXT_PAUSED: ("next_paused", "next_paused_about"),
    LineKind.NEXT_QUEUED: ("next_queued", "next_queued_about"),
    LineKind.HAND_OVER: ("hand_over", "hand_over_about"),
}
"""The plain line and the line naming the request (`{about}`) of each kind about another
request (`ConversationMessages` fields)."""
