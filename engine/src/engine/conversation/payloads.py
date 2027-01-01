"""Conversation-level button payloads (menu, clarify, the conversation's own yes/no
questions, the emergency button).

A graph's choices carry a `ButtonPayload` (traversal + node + option). Choices the
conversation manager offers itself are not bound to a node, so they use this codec:
`re1c:<kind>:<argument>`. Both are matched by form, without a model call.
"""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from engine.domain.traversal import TraversalId

PREFIX = "re1c"


class PayloadKind(StrEnum):
    INTENT = "intent"
    """Start (or resume) the graph serving an intent (menu, clarify, deferred intents)."""
    TOPIC = "topic"
    """An open objective (clarify); the argument is the objective id."""
    CONTINUE = "continue"
    """"Yes" to the conversation's own question about an objective (argument: its id)."""
    LEAVE = "leave"
    """"No" to the conversation's own question about an objective (argument: its id)."""
    HAZARD = "hazard"
    """The emergency button shown when no model could read a message."""


@dataclass(frozen=True, slots=True)
class ConversationPayload:
    kind: PayloadKind
    argument: str

    def encode(self) -> str:
        return f"{PREFIX}:{self.kind.value}:{self.argument}"

    @classmethod
    def decode(cls, raw: str) -> "ConversationPayload | None":
        parts = raw.strip().split(":", 2)
        if len(parts) != 3 or parts[0] != PREFIX or not parts[2]:
            return None
        try:
            kind = PayloadKind(parts[1])
        except ValueError:
            return None
        return cls(kind, parts[2])

    @property
    def traversal_id(self) -> TraversalId | None:
        try:
            return TraversalId(UUID(hex=self.argument))
        except ValueError:
            return None

    @property
    def uuid(self) -> UUID | None:
        try:
            return UUID(hex=self.argument)
        except ValueError:
            return None


def intent_payload(intent: str) -> str:
    return ConversationPayload(PayloadKind.INTENT, intent).encode()


def traversal_payload(kind: PayloadKind, traversal_id: UUID) -> str:
    return ConversationPayload(kind, traversal_id.hex).encode()


def objective_payload(kind: PayloadKind, objective: UUID) -> str:
    return ConversationPayload(kind, objective.hex).encode()


HAZARD_PAYLOAD = ConversationPayload(PayloadKind.HAZARD, "-").encode()
"""`re1c:hazard:-`: the emergency graph starts with the reserved button id `hazard`."""
