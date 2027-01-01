"""`user: {button: id}` → the payload the channel would send back (Layer 1, no model).

A customer can only press a button they were shown, so the id is looked up among the choices of
the latest reply of the current conversation: a graph choice's `ButtonPayload` option id, a
conversation choice's argument (menu intent, topic, the yes/no of the conversation's own
question), or its label. When the reply showed no such choice but the current traversal's
pending question has that option (a channel that renders the options itself), its
`ButtonPayload` is built directly.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import JsonValue

from engine.conversation.payloads import ConversationPayload, PayloadKind
from engine.domain.outcome import NeedInput
from engine.domain.traversal import TraversalId
from engine.response.composer_types import ButtonPayload
from engine.response.outbox import payload_message
from simulator.driver import ActionFailed


@dataclass(frozen=True, slots=True)
class ShownChoice:
    label: str
    payload: str


def shown_choices(content: Mapping[str, JsonValue]) -> list[ShownChoice]:
    """The choices of one outbound turn (its `OutboundMessage`)."""
    message = payload_message(content)
    return [ShownChoice(choice.label, choice.payload) for choice in message.choices]


def resolve_button(
    button: str,
    *,
    shown: Sequence[ShownChoice],
    pending: tuple[TraversalId, NeedInput] | None,
) -> str | ActionFailed:
    """The payload for pressing `button`, or why it cannot be pressed."""
    conversation = ConversationPayload.decode(button)
    if conversation is not None and conversation.kind is PayloadKind.INTENT:
        return conversation.encode()
    if button == "@first-offered":
        if shown:
            return shown[0].payload
        if pending is not None and pending[1].options:
            button = pending[1].options[0].id
    by_id = [choice for choice in shown if _choice_id(choice.payload) == button]
    by_label = [choice for choice in shown if choice.label.casefold() == button.casefold()]
    if by_id or by_label:
        return (by_id or by_label)[0].payload
    if pending is not None:
        traversal_id, question = pending
        if any(option.id == button for option in question.options):
            return ButtonPayload(
                traversal_id=traversal_id, node_id=question.node_id, option_id=button
            ).encode()
    offered = [_choice_id(choice.payload) or choice.label for choice in shown]
    if pending is not None:
        offered.extend(option.id for option in pending[1].options)
    listed = ", ".join(dict.fromkeys(offered)) or "none"
    return ActionFailed(f"button {button!r} is not on offer (buttons shown: {listed})")


def _choice_id(payload: str) -> str | None:
    graph_choice = ButtonPayload.decode(payload)
    if graph_choice is not None:
        return graph_choice.option_id
    conversation_choice = ConversationPayload.decode(payload)
    return conversation_choice.argument if conversation_choice is not None else None
