"""Channel-neutral outbound messages and the button payload codec.

The composer turns a `TraversalOutcome` into `OutboundMessage`s; each channel renders
them within its limits (`engine.channels.rendering`). A choice the customer can tap carries a
`ButtonPayload` (traversal id + node id + option id), so the answer is bound to the question
that offered it without a model call (form match, `engine.conversation.form_match`).
"""

import re
from typing import Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from engine.domain.errors import EngineError
from engine.domain.language import ReplyLanguage
from engine.domain.outcome import StoredAttachment
from engine.domain.traversal import TraversalId
from engine.domain.turn import TurnId

PAYLOAD_VERSION = "re1"
PAYLOAD_MAX_CHARS = 200
"""The tightest provider limit on a reply id (WhatsApp list row ids), so one payload fits all."""

_NODE_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class PayloadTooLong(EngineError):
    """An option id is too long to fit a button payload; the composer must shorten or page."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ButtonPayload(_Model):
    """What a tapped button or list row returns: `re1:<traversal hex>:<node id>:<option id>`."""

    traversal_id: UUID
    node_id: str = Field(pattern=_NODE_ID.pattern)
    option_id: str = Field(min_length=1)

    def encode(self) -> str:
        encoded = f"{PAYLOAD_VERSION}:{self.traversal_id.hex}:{self.node_id}:{self.option_id}"
        if len(encoded) > PAYLOAD_MAX_CHARS:
            raise PayloadTooLong(
                f"button payload for node '{self.node_id}' is {len(encoded)} chars "
                f"(max {PAYLOAD_MAX_CHARS})"
            )
        return encoded

    @classmethod
    def decode(cls, raw: str) -> Self | None:
        """The payload, or None if `raw` is not one of ours (free text, stale format)."""
        parts = raw.strip().split(":", 3)
        if len(parts) != 4 or parts[0] != PAYLOAD_VERSION:
            return None
        _, traversal_hex, node_id, option_id = parts
        if not _NODE_ID.fullmatch(node_id) or not option_id:
            return None
        try:
            traversal_id = UUID(hex=traversal_hex)
        except ValueError:
            return None
        return cls(traversal_id=traversal_id, node_id=node_id, option_id=option_id)

    @property
    def traversal(self) -> TraversalId:
        return TraversalId(self.traversal_id)


class Choice(_Model):
    """One selectable option: a label and the payload it returns."""

    label: str = Field(min_length=1)
    payload: str = Field(min_length=1, max_length=PAYLOAD_MAX_CHARS)
    description: str | None = None


class LinkCard(_Model):
    url: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = None


class OutboundMessage(_Model):
    """One customer-facing message: text plus at most one interactive part.

    `choices` are rendered as buttons when they fit the channel's button limit and as a
    (paged) list otherwise; `list_label` is the list's open-button text.
    """

    text: str
    choices: tuple[Choice, ...] = ()
    list_label: str = "Options"
    link: LinkCard | None = None
    attachments: tuple[StoredAttachment, ...] = Field(default=(), exclude_if=lambda refs: not refs)
    response_id: str | None = None
    """The graph response this message came from (for audit and re-composition)."""
    digits: int | None = Field(default=None, ge=1)
    """The question's answer is a number of at most this many digits (a phone call then takes
    it from the keypad as well as speech). None: not a number, or the length is not known."""
    end_call: bool = False
    """The conversation is over: a phone call hangs up once this has been spoken."""
    voice_transfer_to: str | None = Field(default=None, exclude_if=lambda value: value is None)
    """The route key requested after the final phone reply has been spoken."""
    voice_transfer_turn_id: TurnId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    """The inbound turn that binds the transfer to the call that requested it."""
    voice_reply_turn_id: TurnId | None = Field(default=None, exclude=True)
    """The voice turn chosen when this reply was queued, even when it has no answer key."""
    asynchronous_voice_reply: bool = Field(default=False, exclude=True)
    """A runtime wake without a new caller turn."""
    reply_language: ReplyLanguage | None = None
    """An explicitly accepted reply language. The text here stays the source text: the Kafka
    delivery says it in this language when the speaking step is on, and the
    platform stores the choice as the customer's preference."""
    delivery_key: str | None = Field(default=None, exclude=True)
    """The outbox dedupe key of a message the runtime already enqueued; not part
    of the stored payload (the outbox row holds it)."""
    welcome_length: int = Field(default=0, exclude=True, repr=False, ge=0)
    """Length of the prefix reserved for delivery and the transcript."""
    hidden: dict[str, int] = Field(default_factory=dict, exclude=True, repr=False)
    """How often each `never_send` entry was hidden in the text. Stored beside the
    message, not in it."""

    @property
    def context_text(self) -> str:
        return self.text[self.welcome_length :]

    @model_validator(mode="after")
    def _one_interactive_part(self) -> "OutboundMessage":
        if self.choices and self.link is not None:
            raise ValueError("a message carries choices or a link card, not both")
        if self.voice_transfer_to is not None and (self.choices or self.digits is not None):
            raise ValueError("the final voice transfer reply cannot ask for input")
        if not (self.text.strip() or self.choices or self.link or self.attachments):
            raise ValueError("an outbound message needs text, choices, a link card, or attachments")
        return self
