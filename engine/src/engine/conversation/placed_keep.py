"""The answers a placement kept, as they are stored on the objective:
the masked label for logs and the visit audit, and the keep-or-change question a question asks
before using a value given earlier or a free-text value (`engine.nodes.prefill.placed_prefill`).
"""

from datetime import datetime, timedelta
from uuid import UUID

from engine.conversation.messages import ConversationMessages
from engine.conversation.placement import KeptAnswer, PlacementRecord
from engine.domain.placement import PlacedAnswer


def placed_confirm(text: ConversationMessages, answer: KeptAnswer) -> str | None:
    """The keep-or-change question of a placed answer, or None to skip with it: a value given
    earlier in the conversation is always asked (its label is
    masked when personal), a free-text value from the message too."""
    if answer.origin == "given":
        return text.given_confirm.format(label=answer.shown or answer.label)
    return text.placed_confirm.format(value=answer.value) if answer.free_text else None


def placed_answers(
    placement: PlacementRecord,
    text: ConversationMessages,
    *,
    now: datetime,
    max_age: timedelta,
    turn: UUID | None,
) -> list[PlacedAnswer]:
    """`placement`'s answers as kept on its objective; `turn`: the message that gave them
    (None when no message did: the listener's hand-over)."""
    return [
        PlacedAnswer(
            key=answer.key,
            value=answer.value,
            observed_at=now,
            max_age=max_age,
            label=answer.label,
            confirm=placed_confirm(text, answer),
            jump=answer.key == placement.jump,
            turn=str(turn) if turn is not None else None,
            given=offered_once(placement, answer),
        )
        for answer in placement.answers
    ]


def offered_once(placement: PlacementRecord, answer: KeptAnswer) -> bool:
    """A value given earlier is offered once in a run (`PlacedAnswer.given`),
    unless the customer's reply points to it at the question they are being asked: that
    offer is their request. A message that starts a workflow may point to the value too,
    but it is then offered at the first question that takes it, like any other."""
    pointed = answer.referred and answer.key == placement.offered_at
    return answer.origin == "given" and not pointed
