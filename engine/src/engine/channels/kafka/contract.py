"""The platform's Kafka message contract: the only module that knows their JSON.

Bodies are raw JSON (camelCase, upper-case enums, ISO-8601 instants); the record key is the
user id; the headers `eventId`, `eventType` and `correlationId` are UTF-8 bytes. Unknown
fields are ignored. Personal data (`address`, `mobileNumber`, text) is never logged here.
"""

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import TypeGuard
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic.alias_generators import to_camel

from engine.conversation.turn_gateway import InboundMessage
from engine.domain.contact import ContactChannel
from engine.domain.language import fold_digits
from engine.domain.outcome import StoredAttachment
from engine.domain.values import JsonValue

EVENT_ID = "eventId"
EVENT_TYPE = "eventType"
CORRELATION_ID = "correlationId"

MESSAGE_INBOUND = "message.inbound"
MESSAGE_OUTBOUND = "message.outbound"
SESSION_MOBILE_NUMBER_UPDATED = "session.mobile_number_updated"
# What the platform reports about a phone call on the inbound topic. The engine acts on none of
# them yet; they are expected, so they are skipped rather than dead-lettered.
CALL_EVENTS = frozenset({"call.started", "call.ended", "message.played"})

META_KEY = "meta"
"""Where the inbound metadata sits in the inbound turn's content."""


class MappingError(ValueError):
    """An explicit platform mapping failure that retrying cannot repair."""


class ContentType(StrEnum):
    TEXT = "TEXT"
    IMAGE = "IMAGE"
    DOCUMENT = "DOCUMENT"
    VOICE_NOTE = "VOICE_NOTE"
    LOCATION = "LOCATION"
    INTERACTIVE = "INTERACTIVE"
    TEMPLATE = "TEMPLATE"
    SYSTEM_EVENT = "SYSTEM_EVENT"


class _Wire(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="ignore", frozen=True
    )


class Reply(_Wire):
    id: str
    title: str | None = None
    description: str | None = None
    """A list row's second line (WhatsApp row description); outbound options only."""


class MessageContent(_Wire):
    type: ContentType
    text: str | None = None
    reply: Reply | None = None
    options: list[Reply] = Field(default_factory=list)
    attachments: tuple[StoredAttachment, ...] = Field(default=(), exclude_if=lambda refs: not refs)


class InboundWire(_Wire):
    message_id: UUID
    user_id: UUID
    channel: str
    address: str
    content: MessageContent
    external_message_id: str | None = None
    call_id: str | None = None
    language: str | None = None
    language_request: str | None = None
    effective_language: str | None = None
    sent_at: datetime | None = None
    received_at: datetime | None = None
    session_id: UUID | None = None
    mobile_number: str | None = None
    timings: object = None
    """How long the channel's own stages took for this message, in milliseconds (a phone call's
    speech-to-text, end of utterance, translation, ...). Names are the channel's. Not validated,
    so its shape can never refuse a message; only an object of numbers is read."""
    metadata: object = None
    """Free channel facts of any shape; only a `timings` map and `...Ms` numbers in an object
    are read."""


class CollectDigitsWire(_Wire):
    max_digits: int


class VoiceWire(_Wire):
    """What the voice agent does with a reply on a phone call; other channels ignore it."""

    collect_digits: CollectDigitsWire | None = None
    end_call: bool | None = None
    transfer_to: str | None = None
    language: str | None = None
    """The language this record's text is really in, as a speech locale (`bn-IN`, `hi-IN`,
    `en-IN`); it picks the voice for this reply only. Sent only when the speaking step is on;
    `en-IN` then means the engine fell back to its source text."""


class OutboundWire(_Wire):
    message_id: UUID
    user_id: UUID
    in_reply_to: UUID | None = None
    content: MessageContent
    created_at: datetime
    voice: VoiceWire | None = None
    customer_language: str | None = None
    """The language the customer's message was in, as the engine read it (`hi`, `bn`, `en`).
    It says nothing about the reply's own text: that is the engine's source language unless
    the speaking step is on, and on a phone call `voice.language` then names it."""
    reply_language: str | None = None
    conversation_id: UUID | None = None
    said_language: str | None = None
    """`saidLanguage`: the language the engine really wrote this record's `content.text` in
    (`bn`, `hi`, `en`). Sent only when the speaking step produced that text; left
    out when the source text went out (a fallback, the step off, English on a chat). The
    platform must treat its absence as "not known", never as English."""
    said_script: str | None = None
    """`saidScript`: `latin` when a Bengali or Hindi text is written in Latin letters, as the
    customer types it. Left out for a text in the language's own script and for English."""


class SessionMobileNumberUpdated(_Wire):
    session_id: UUID
    user_id: UUID
    mobile_number: str


@dataclass(frozen=True, slots=True)
class Unsupported:
    """A record the engine does not handle; `reason` is safe to log (no personal data)."""

    reason: str


@dataclass(frozen=True, slots=True)
class Ignored:
    """A record the engine expects and has nothing to do for; `event_type` is safe to log."""

    event_type: str


@dataclass(frozen=True, slots=True)
class OutRecord:
    key: str
    headers: dict[str, bytes]
    body: bytes


_NON_DIGITS = re.compile(r"\D")
_MOBILE_DIGITS = re.compile(r"\d{7,15}")
_INDIAN_MOBILE = re.compile(r"(?:91|0)?([6-9][0-9]{9})")


def digits(number: str) -> str:
    """`number` as E.164 digits without '+' (formatting characters dropped)."""
    return _NON_DIGITS.sub("", number)


def is_mobile(number: str) -> bool:
    return _MOBILE_DIGITS.fullmatch(digits(number)) is not None


def _whatsapp_user_keys(address: str, mobile: str | None) -> tuple[str, str | None]:
    sender = digits(address)
    indian = _INDIAN_MOBILE.fullmatch(sender)
    if indian is None:
        return sender, None
    local = indian[1]
    # Preserve a legacy local key only when the immutable sender address confirms it.
    international = f"91{local}"
    return (local, international) if mobile == local else (international, local)


def parse_inbound(
    body: bytes | None,
    headers: Mapping[str, bytes],
    channel_map: Mapping[str, str],
) -> InboundMessage | Unsupported | Ignored:
    """Map a `message.inbound` record to an engine `InboundMessage`, or say why not."""
    event_type = header(headers, EVENT_TYPE)
    if event_type in CALL_EVENTS:
        return Ignored(event_type)
    if event_type is not None and event_type != MESSAGE_INBOUND:
        return Unsupported(f"event type {event_type}")
    if not body:
        return Unsupported("empty body")
    try:
        wire = InboundWire.model_validate_json(body)
    except ValidationError:
        return Unsupported("body does not match the inbound contract")
    channel = channel_map.get(wire.channel)
    if channel is None:
        return Unsupported(f"channel {wire.channel} is not mapped")
    text, button = _customer_input(wire.content)
    if text is None and button is None:
        return Unsupported(f"content type {wire.content.type} without text or reply")
    mobile = digits(wire.mobile_number) if wire.mobile_number else None
    is_web = wire.channel == ContactChannel.WEB
    is_whatsapp = wire.channel == ContactChannel.WHATSAPP
    alternate_user_key = None
    if is_whatsapp:
        user_key, alternate_user_key = _whatsapp_user_keys(wire.address, mobile)
    else:
        user_key = str(wire.user_id) if is_web else (mobile or digits(wire.address))
    if not user_key:
        return Unsupported("no user key")
    metadata: dict[str, JsonValue] = {
        "userId": str(wire.user_id),
        "sessionId": None if wire.session_id is None else str(wire.session_id),
        "messageId": str(wire.message_id),
        "eventId": header(headers, EVENT_ID),
        "correlationId": header(headers, CORRELATION_ID),
        "channel": wire.channel,
        "callId": wire.call_id,
        "language": wire.language,
        "mobileNumber": mobile,
    }
    if wire.language_request is not None:
        metadata["languageRequest"] = wire.language_request
    if wire.effective_language is not None:
        metadata["effectiveLanguage"] = wire.effective_language
    return InboundMessage(
        channel=channel,
        user_key=user_key,
        channel_msg_id=str(wire.message_id),
        text=text,
        button=button,
        metadata=metadata,
        trace=_trace_facts(wire, headers),
        contact_channel=wire.channel,
        mobile=mobile if is_web else None,
        verified_channel_session_id=wire.session_id if is_whatsapp else None,
        channel_received_at=wire.received_at if is_whatsapp else None,
        alternate_user_key=alternate_user_key,
    )


MAX_TIMINGS = 16
_MAX_DURATION_MS = 86_400_000
"""One day: no stage of one message takes longer, so a larger number is not a timing."""
_TIMING_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,39}")


def _trace_facts(
    wire: InboundWire, headers: Mapping[str, bytes]
) -> dict[str, str | int | float | bool | None]:
    """Ids and timings for the turn's trace: none of them personal data (no address, mobile
    number or user id). Empty values are left out."""
    facts: dict[str, str | int | float | bool | None] = {
        "message_id": str(wire.message_id),
        "correlation_id": header(headers, CORRELATION_ID),
        "event_id": header(headers, EVENT_ID),
        "call_id": wire.call_id,
        "session_id": None if wire.session_id is None else str(wire.session_id),
        "language": wire.language,
        "platform_channel": wire.channel,
    }
    facts = {name: value for name, value in facts.items() if value}
    try:
        timings = _timings(wire)
    except Exception:  # timings are for the trace only: they never fail a customer's message
        timings = {}
    for name, value in timings.items():
        facts[f"voice.{name}"] = value
    return facts


def _timings(wire: InboundWire) -> dict[str, int | float]:
    """Numbers under `timings` (top level or in `metadata`) and `...Ms` numbers in `metadata`.
    Anything else there is ignored; at most `MAX_TIMINGS` are kept."""
    metadata = wire.metadata if isinstance(wire.metadata, dict) else {}
    nested = metadata.get("timings")
    found: dict[str, object] = {
        **{name: value for name, value in metadata.items() if name.endswith("Ms")},
        **(nested if isinstance(nested, dict) else {}),
        **(wire.timings if isinstance(wire.timings, dict) else {}),
    }
    timings: dict[str, int | float] = {}
    for name, value in found.items():
        if len(timings) >= MAX_TIMINGS:
            break
        if _is_duration(value) and _TIMING_NAME.fullmatch(name):
            timings[name] = value
    return timings


def _is_duration(value: object) -> TypeGuard[int | float]:
    """A finite number of sensible size. An integer too large for a float is refused here:
    `math.isfinite` would raise on it."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    if isinstance(value, int):
        return abs(value) <= _MAX_DURATION_MS
    return math.isfinite(value) and abs(value) <= _MAX_DURATION_MS


def _customer_input(content: MessageContent) -> tuple[str | None, str | None]:
    if content.reply is not None and content.reply.id:
        return None, content.reply.id
    if content.text is not None and content.text.strip():
        # A number typed or transcribed in Bengali or Devanagari digits is the same number:
        # patterns, validators and connectors only know 0-9.
        return fold_digits(content.text), None
    return None, None


def header(headers: Mapping[str, bytes], name: str) -> str | None:
    value = headers.get(name)
    return None if value is None else value.decode("utf-8", errors="replace")


def outbound_record(
    *,
    message_id: UUID,
    user_id: str,
    in_reply_to: str | None,
    correlation_id: str | None,
    text: str,
    options: list[tuple[str, str, str | None]],
    created_at: datetime,
    event_id: UUID,
    collect_digits: int | None = None,
    end_call: bool = False,
    customer_language: str | None = None,
    reply_language: str | None = None,
    conversation_id: UUID | None = None,
    attachments: tuple[StoredAttachment, ...] = (),
    voice_transfer_to: str | None = None,
    voice_language: str | None = None,
    said_language: str | None = None,
    said_script: str | None = None,
) -> OutRecord:
    """A `message.outbound` record: TEXT, or INTERACTIVE when it offers `(id, title,
    description)` options (the description is a list row's second line, None for none)."""
    content = MessageContent(
        type=ContentType.INTERACTIVE if options else ContentType.TEXT,
        text=text,
        options=[Reply(id=i, title=t, description=d) for i, t, d in options],
        attachments=attachments,
    )
    wire = OutboundWire(
        message_id=message_id,
        user_id=UUID(user_id),
        in_reply_to=None if in_reply_to is None else UUID(in_reply_to),
        content=content,
        created_at=created_at,
        voice=(
            VoiceWire(
                collect_digits=(
                    None if collect_digits is None else CollectDigitsWire(max_digits=collect_digits)
                ),
                end_call=True if end_call else None,
                transfer_to=voice_transfer_to,
                language=voice_language,
            )
            if (
                collect_digits is not None
                or end_call
                or voice_transfer_to is not None
                or voice_language is not None
            )
            else None
        ),
        customer_language=customer_language,
        reply_language=reply_language,
        conversation_id=conversation_id,
        said_language=said_language,
        said_script=said_script,
    )
    return _record(user_id, MESSAGE_OUTBOUND, event_id, correlation_id, wire)


def session_mobile_record(
    *,
    session_id: str,
    user_id: str,
    mobile_number: str,
    correlation_id: str | None,
    event_id: UUID,
) -> OutRecord:
    wire = SessionMobileNumberUpdated(
        session_id=UUID(session_id), user_id=UUID(user_id), mobile_number=mobile_number
    )
    return _record(user_id, SESSION_MOBILE_NUMBER_UPDATED, event_id, correlation_id, wire)


def _record(
    key: str, event_type: str, event_id: UUID, correlation_id: str | None, wire: _Wire
) -> OutRecord:
    headers = {EVENT_ID: str(event_id).encode(), EVENT_TYPE: event_type.encode()}
    if correlation_id:
        headers[CORRELATION_ID] = correlation_id.encode()
    body = json.dumps(wire.model_dump(mode="json", by_alias=True, exclude_none=True))
    return OutRecord(key=key, headers=headers, body=body.encode())
