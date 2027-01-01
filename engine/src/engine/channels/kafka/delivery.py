"""Kafka delivery: a reply becomes `message.outbound` records on the outbound topic.

`KafkaDelivery` is the `ChannelDelivery` of one engine channel, driven by the outbox loop. The
record needs the inbound message a reply answers (user id, `inReplyTo`, correlation id): the
inbound turn id is the outbox dedupe key's prefix, else the conversation's latest inbound turn.
Message and event ids are UUIDv5 of the outbox dedupe key, so a retry republishes the same
records and the platform de-duplicates. `KafkaContactPhonePublisher` sends
`session.mobile_number_updated`. Nothing here ever publishes `session.resolved` (the platform
closes sessions).

With a `ReplySpeaker` (`conversation.speaking.enabled`) the outbox loop first calls
`prepare` outside any unit of work: each reply's texts are said in the customer's reply
language and the checked result is kept in this process by outbox key. `deliver` then sends
the prepared texts and never calls a model. Parts are planned from the source text first, so
the number of records, their ids, option ids and voice instructions never depend on the
model; a text that was not prepared or did not pass its checks goes out as the source text.
Stored turns and outbox payloads stay the source text. A chat menu is never half one language
and half another: when one of its titles or descriptions has no accepted wording, the whole
menu goes out in the source language. Each record says which language the step
really said its text in (`saidLanguage`, `saidScript`), and each prepared reply is reported in
one `speaking.reply` log event that holds no customer or reply text.
"""

import asyncio
import json
import re
from collections import Counter, OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from uuid import NAMESPACE_URL, UUID, uuid5

from engine.channels.kafka.broker import RecordProducer
from engine.channels.kafka.contract import (
    META_KEY,
    OutRecord,
    outbound_record,
    session_mobile_record,
)
from engine.channels.port import Delivered, DeliveryFailed, DeliveryResult
from engine.channels.rendering import PLATFORM_LIMITS, ChannelLimits, lay_out_choices
from engine.conversation.turn_gateway import voice_call_id
from engine.domain.clock import Clock
from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.language import (
    ReplyLanguage,
    fold_digits,
    language_code,
    script_language,
    supported_language,
)
from engine.domain.turn import TurnId
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory
from engine.response.composer_types import OutboundMessage
from engine.response.speaking import MenuFrames, ReplySpeaker, Segment, SpeakRequest, Spoken

log = get_logger(__name__)

_NAMESPACE = uuid5(NAMESPACE_URL, "urn:resolution-engine:kafka")
CHOOSE_PROMPT = "Please choose one:"
_RECENT_TURNS = 50
SOURCE_LANGUAGE: ReplyLanguage = "en"
"""The language the engine composes replies in (graph responses and conversation messages)."""
VOICE_LOCALES: dict[ReplyLanguage, str] = {"bn": "bn-IN", "hi": "hi-IN", "en": "en-IN"}
_PREPARED_KEPT = 2048
LATIN_SCRIPT = "latin"
"""`saidScript` of a Bengali or Hindi text written in Latin letters."""


def message_uuid(key: str, index: int) -> UUID:
    return uuid5(_NAMESPACE, f"message:{key}:{index}")


def split_text(text: str, limit: int) -> list[str]:
    """`text` in pieces of at most `limit` characters, cut at a line or word break if one is
    near the end of the piece."""
    pieces: list[str] = []
    rest = text.strip()
    while len(rest) > limit:
        cut = max(rest.rfind("\n", 0, limit), rest.rfind(" ", 0, limit))
        if cut < limit // 2:
            cut = limit
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    if rest:
        pieces.append(rest)
    return pieces


@dataclass(frozen=True, slots=True)
class _Part:
    text: str
    options: tuple[tuple[str, str, str | None], ...] = ()
    collect_digits: int | None = None
    """On a phone call: the answer may be keyed in, at most this many digits."""
    end_call: bool = False
    transfer_to: str | None = None


def plan_parts(message: OutboundMessage, limits: ChannelLimits = PLATFORM_LIMITS) -> list[_Part]:
    """The records one reply becomes: text, and its options with a text that fits beside them
    (a text over the interactive limit goes first, then a short prompt carries the options)."""
    text = message.text.strip()
    if message.link is not None:
        text = f"{text}\n\n{message.link.title}: {message.link.url}".strip()
    options = tuple(
        (choice.payload[: limits.option_id_max], choice.label, choice.description)
        for choice in lay_out_choices(message, limits).choices
    )
    if not options:
        chunks = split_text(text, limits.text_max)
        return [_Part(chunk) for chunk in chunks] or ([_Part("")] if message.attachments else [])
    if not text:
        return [_Part(CHOOSE_PROMPT, options)]
    if len(text) <= limits.interactive_text_max:
        return [_Part(text, options)]
    chunks = split_text(text, limits.text_max)
    return [*(_Part(chunk) for chunk in chunks), _Part(CHOOSE_PROMPT, options)]


KEYPAD_OPTIONS = 9
"""Options a caller can pick with one key (1-9); the voice agent maps the key to the option."""
SPOKEN_CHOOSE_PROMPT = "Please choose."
KEYPAD_HINT = "You can say it, or enter it on your keypad."
_MARKUP = re.compile(r"[*_~`#>]+|^\s*[-•]\s+", re.MULTILINE)
# The zero width joiner glues emoji together, but next to a Bengali or Devanagari character it
# is spelling (the ya-phala after a ra, U+09B0 U+200D U+09CD U+09AF), and stays.
_SYMBOLS = re.compile(
    "[\U0001f000-\U0001faff\u2600-\u27bf\ufe0f]|(?<![\u0900-\u09ff])\u200d(?![\u0900-\u09ff])"
)


# "Type 'menu'" is written for a chat: a caller is told to say it.
_TYPE = re.compile(r"\b([Tt])ype(?=\s+['\"\u2018\u201c])")


def spoken(text: str) -> str:
    """`text` as a voice can read it: no chat markup, emoji or list bullets, and "say" where a
    chat reply tells the customer to type a quoted word."""
    plain = _SYMBOLS.sub("", _MARKUP.sub("", text))
    said = _TYPE.sub(lambda match: "Say" if match.group(1) == "T" else "say", plain)
    return " ".join(said.split())


def plan_spoken_parts(message: OutboundMessage) -> list[_Part]:
    """One reply for a phone call: a caller cannot see buttons, so the options are read out,
    each with the key that picks it ("Say or press 1 for …"). Labels are spoken in full; the
    option ids go along so the voice agent can turn a key press into the option."""
    if message.voice_transfer_to is not None:
        announcement = spoken(message.text)
        return [_Part(announcement, transfer_to=message.voice_transfer_to)] if announcement else []
    text = _spoken_text(message)
    if not message.choices:
        if message.digits is not None and text:
            return [_Part(f"{text} {KEYPAD_HINT}", collect_digits=message.digits)]
        return [_Part(text, end_call=message.end_call)] if text else []
    keyed = message.choices[:KEYPAD_OPTIONS]
    rest = message.choices[KEYPAD_OPTIONS:]
    menu = "Say or press " + ", ".join(
        f"{number} for {spoken(choice.label)}" for number, choice in enumerate(keyed, start=1)
    )
    if rest:
        menu += ". Or say " + ", ".join(spoken(choice.label) for choice in rest)
    options = tuple((choice.payload, spoken(choice.label), None) for choice in keyed)
    return [_Part(f"{text or SPOKEN_CHOOSE_PROMPT} {menu}.", options)]


def _spoken_text(message: OutboundMessage) -> str:
    text = spoken(message.text)
    if message.link is not None:
        text = f"{text} {spoken(message.link.title)}".strip()
    return text


_DIGIT_RUN = re.compile(r"\d+")
_AMOUNT_BEFORE = re.compile(r"(?:₹|\brs\.?|\binr)\s*$", re.IGNORECASE)
_AMOUNT_AFTER = re.compile(r"\s*(?:/-|rupees?\b|rs\b|inr\b)", re.IGNORECASE)


def identifier_runs(source: str, min_digits: int) -> frozenset[str]:
    """The digit runs of `source` that are identifiers to read out digit by digit: long
    enough, and not part of an amount or a formatted number (no currency sign or word beside
    it, no comma or decimal point touching it, not inside a word)."""
    found: set[str] = set()
    for match in _DIGIT_RUN.finditer(source):
        run = match.group(0)
        before, after = source[: match.start()], source[match.end() :]
        if len(run) < min_digits or _AMOUNT_BEFORE.search(before) or _AMOUNT_AFTER.match(after):
            continue
        if before[-1:].isalnum() or before[-1:] in {",", ".", "₹"} or after[:1].isalnum():
            continue
        if after[:1] in {",", "."} and after[1:2].isdigit():
            continue
        found.add(run)
    return frozenset(found)


def space_identifiers(source: str, text: str, min_digits: int) -> str:
    """`text` with the identifiers of `source` written one digit at a time ("3 4 0 1 …"), so
    a voice reads a number digit by digit and not as lakhs. Which runs are identifiers is
    decided on the source text: in a restated text the words around an amount differ."""
    runs = identifier_runs(fold_digits(source), min_digits)
    if not runs:
        return text

    def spaced(match: re.Match[str]) -> str:
        run = match.group(0)
        return " ".join(run) if run in runs else run

    return re.sub(r"(?<![0-9A-Za-z.,₹])\d+(?![0-9A-Za-z])(?![.,]\d)", spaced, text)


def inbound_meta(turn: TurnRecord) -> Mapping[str, object] | None:
    meta = turn.content.get(META_KEY)
    return meta if isinstance(meta, dict) and meta.get("userId") else None


async def find_inbound(
    uow: UnitOfWork,
    conversation_id: ConversationId,
    dedupe_key: str | None,
    *,
    bound_turn_id: TurnId | None = None,
    require_bound_turn: bool = False,
    recent: Sequence[TurnRecord] | None = None,
) -> tuple[TurnRecord | None, bool]:
    """The inbound turn a reply answers, and whether it was named (the outbox dedupe key's
    prefix) or is just the conversation's latest inbound turn (background replies)."""
    named = await _named_inbound(uow, conversation_id, dedupe_key)
    if named is not None:
        return named, True
    if bound_turn_id is not None:
        return await _named_inbound(uow, conversation_id, str(bound_turn_id)), False
    if require_bound_turn:
        return None, False
    if recent is None:
        recent = await uow.turns.recent(conversation_id, limit=_RECENT_TURNS)
    return _latest_inbound(recent), False


async def find_context(
    uow: UnitOfWork,
    conversation_id: ConversationId,
    dedupe_key: str | None,
    *,
    bound_turn_id: TurnId | None = None,
    require_bound_turn: bool = False,
) -> tuple[TurnRecord | None, bool, list[TurnRecord]]:
    """`find_inbound`, plus the conversation's recent turns (newest first), from which the
    reply language is worked out."""
    recent = await uow.turns.recent(conversation_id, limit=_RECENT_TURNS)
    inbound, named = await find_inbound(
        uow,
        conversation_id,
        dedupe_key,
        bound_turn_id=bound_turn_id,
        require_bound_turn=require_bound_turn,
        recent=recent,
    )
    return inbound, named, recent


async def _named_inbound(
    uow: UnitOfWork, conversation_id: ConversationId, dedupe_key: str | None
) -> TurnRecord | None:
    try:
        named = await uow.turns.get(TurnId(UUID(_answered(dedupe_key))))
    except ValueError:
        return None
    if (
        named is not None
        and named.direction is TurnDirection.IN
        and named.conversation_id == conversation_id
        and inbound_meta(named) is not None
    ):
        return named
    return None


def _answered(dedupe_key: str | None) -> str:
    """The inbound turn id an outbox key starts with (or whatever else it starts with)."""
    return (dedupe_key or "").split(":", 1)[0]


def _latest_inbound(recent: Sequence[TurnRecord]) -> TurnRecord | None:
    for turn in recent:
        if turn.direction is TurnDirection.IN and inbound_meta(turn) is not None:
            return turn
    return None


def customer_language(turn: TurnRecord) -> str | None:
    """Original WhatsApp locale or the model's language, from current or legacy records.
    An unsupported switch never accepts the command's wording as a new preference."""
    understanding = turn.understanding or {}
    plan = understanding.get("plan")
    if isinstance(plan, dict) and _unsupported_switch(plan):
        return None
    meta = inbound_meta(turn)
    original = (
        meta.get("language") if meta is not None and meta.get("channel") == "WHATSAPP" else None
    )
    if isinstance(original, str) and (language := supported_language(original)) is not None:
        return language
    if "version" in understanding:
        proposed = understanding.get("reading") if understanding.get("source") == "model" else None
    else:
        proposed = understanding.get("proposed")
    value = proposed.get("language") if isinstance(proposed, dict) else None
    return language_code(value) if isinstance(value, str) else None


def _unsupported_switch(plan: Mapping[str, object]) -> bool:
    """The message asked for a reply language we do not speak: alone (the plan's action) or
    beside a request (the plan's `language`)."""
    return any(
        isinstance(change, dict)
        and change.get("kind") == "LanguageChange"
        and change.get("language") is None
        for change in (plan.get("action"), plan.get("language"))
    )


def _explicit_language(turn: TurnRecord) -> ReplyLanguage | None:
    """The reply language an outbound turn accepted explicitly, if it did."""
    message = turn.content.get("message")
    value = message.get("reply_language") if isinstance(message, dict) else None
    return supported_language(value) if isinstance(value, str) else None


def _has_letters(turn: TurnRecord) -> bool:
    text = turn.content.get("text")
    return isinstance(text, str) and any(char.isalpha() for char in text)


def _detected_language(turn: TurnRecord) -> ReplyLanguage | None:
    """The supported language the customer's message was read in. A message with no letters
    (a typed number, a button) says nothing about language."""
    if not _has_letters(turn):
        return None
    language = customer_language(turn)
    if language is not None:
        return supported_language(language)
    return _script_language(turn)


def _script_language(turn: TurnRecord) -> ReplyLanguage | None:
    """The language of a typed message's own letters, when the model read none (it could not
    tell, or no model answered). Never for a tap: an option's title is our wording."""
    understanding = turn.understanding or {}
    plan = understanding.get("plan")
    text = turn.content.get("text")
    if (
        understanding.get("source") not in ("model", "screen", "none")
        or (isinstance(plan, dict) and _unsupported_switch(plan))
        or not isinstance(text, str)
    ):
        return None
    return script_language(text)


def reply_language_choice(
    message: OutboundMessage,
    *,
    turn_language: ReplyLanguage | None,
    inbound: TurnRecord | None,
    named: bool,
    recent: Sequence[TurnRecord],
    default: ReplyLanguage,
    held: ReplyLanguage | None = None,
) -> tuple[ReplyLanguage, str]:
    """The language a reply is said in, and the rule that chose it (an explicit choice is kept
    apart from a detected language). In order: the change this
    message accepts ("explicit"); the change another message of the same turn accepts
    ("explicit_turn"); the language the channel says the conversation is held in
    (`effectiveLanguage`, sent on every voice turn: "channel"); then `held`, the language the
    customer asked for by name, kept with the conversation until they ask for another
    ("explicit_earlier"); then the language the conversation has settled on
    (`settled_language`), or the default ("default"). The second value is a fixed word for the
    log."""
    if message.reply_language is not None:
        return message.reply_language, "explicit"
    if turn_language is not None:
        return turn_language, "explicit_turn"
    if inbound is not None:
        # The same, when that other message was stored in this turn but delivered earlier:
        # replies newer than the message they answer. A run's own message names no turn; for
        # it `inbound` is the latest one, and a change accepted since then is the newest.
        for turn in recent:
            if turn.turn_id == inbound.turn_id:
                break
            if turn.direction is TurnDirection.OUT and (chosen := _explicit_language(turn)):
                return chosen, "explicit_turn"
    meta = None if inbound is None else inbound_meta(inbound)
    effective = None if meta is None else meta.get("effectiveLanguage")
    if isinstance(effective, str) and (language := supported_language(effective)) is not None:
        return language, "channel"
    if held is not None:
        # `held` is saved when the turn that accepted it ends; the line that accepts it is
        # stored earlier. Until that save, the newest accepted change is in `recent` only.
        newest = next(
            (
                chosen
                for turn in recent
                if turn.direction is TurnDirection.OUT and (chosen := _explicit_language(turn))
            ),
            None,
        )
        return newest or held, "explicit_earlier"
    settled = settled_language(inbound if named else None, recent)
    return settled if settled is not None else (default, "default")


_SWITCH_WORDS = 3
"""A message read in another language moves the conversation to it only when it is written
in that language's own letters or has at least this many words."""
_WORD = re.compile(r"[^\W\d_]+")


def _clear_message(turn: TurnRecord) -> bool:
    """Whether a customer's message is enough to move the conversation to the language it
    was read in: Bengali or Devanagari letters, or a sentence. One or two words in Latin
    letters ("ok", "yes", a name, an option's title) say too little."""
    text = turn.content.get("text")
    if not isinstance(text, str):
        return False
    return _INDIC.search(text) is not None or len(_WORD.findall(text)) >= _SWITCH_WORDS


def settled_language(
    answered: TurnRecord | None, recent: Sequence[TurnRecord]
) -> tuple[ReplyLanguage, str] | None:
    """The language the conversation is held in when the message being answered arrives,
    read oldest to newest from `recent` (newest first), and the rule's name. The first
    language read from the customer starts it. After that it stays, so a short or unread
    message (a tap, a number, "ok") never flips it; it moves when the customer writes a clear
    message in another language (`_clear_message`). A language they asked for by name
    ("explicit_earlier") holds, whatever they write, until they ask for another.
    Names: "detected" (the answered message set it), "detected_earlier", "explicit_earlier",
    "kept" (the answered message was read in another language but was too short to move it).
    None when nothing was read."""
    turns = list(recent)
    if answered is not None:
        for index, turn in enumerate(turns):
            if turn.turn_id == answered.turn_id:
                turns = turns[index:]
                break
        else:
            turns.insert(0, answered)
    language: ReplyLanguage | None = None
    rule = "default"
    for turn in reversed(turns):
        newest = answered is not None and turn.turn_id == answered.turn_id
        if turn.direction is TurnDirection.OUT:
            if (chosen := _explicit_language(turn)) is not None:
                language, rule = chosen, "explicit_earlier"
            continue
        if rule == "explicit_earlier":
            continue
        read = _detected_language(turn)
        if read is None:
            continue
        if language is None or (read != language and _clear_message(turn)):
            language, rule = read, "detected" if newest else "detected_earlier"
        elif read == language:
            if newest:
                rule = "detected"
        elif newest:
            rule = "kept"
    return None if language is None else (language, rule)


def reply_language_for(
    message: OutboundMessage,
    *,
    turn_language: ReplyLanguage | None,
    inbound: TurnRecord | None,
    named: bool,
    recent: Sequence[TurnRecord],
    default: ReplyLanguage,
    held: ReplyLanguage | None = None,
) -> ReplyLanguage:
    """The language a reply is said in (`reply_language_choice`, without the rule's name)."""
    language, _ = reply_language_choice(
        message,
        turn_language=turn_language,
        inbound=inbound,
        named=named,
        recent=recent,
        default=default,
        held=held,
    )
    return language


_INDIC = re.compile("[\u0900-\u09ff]")


def typed_in_latin(
    language: ReplyLanguage, inbound: TurnRecord | None, named: bool, recent: Sequence[TurnRecord]
) -> bool:
    """Whether the customer writes `language` in Latin letters ("mera server slow hai"): true
    when their newest message that was read as this language holds no Bengali or Devanagari
    letter. A chat reply then mirrors that. A language nobody typed (a choice made with a
    button, the default) keeps its own script."""
    if language == SOURCE_LANGUAGE:
        return False
    answered = [inbound] if named and inbound is not None else []
    for turn in (*answered, *recent):
        if turn.direction is TurnDirection.IN and _detected_language(turn) == language:
            text = turn.content.get("text")
            return isinstance(text, str) and _INDIC.search(text) is None
    return False


@dataclass(frozen=True, slots=True)
class _Prepared:
    """The final parts of one reply and the language each part's text is in."""

    parts: tuple[_Part, ...]
    languages: tuple[ReplyLanguage, ...]
    """Per part: the reply language when every text of the part is in it, else the source
    language (it picks the voice on a phone call)."""
    said: tuple[ReplyLanguage | None, ...] = ()
    """Per part: the language the speaking step wrote the part's text in, or None when the
    text is the source text (a fallback, or English on a chat, which needs no step)."""
    roman: bool = False
    """The said texts are Bengali or Hindi in Latin letters."""
    menu_fallback: bool = False
    """A chat menu was put back to the source language because not all of it was said."""


@dataclass(slots=True)
class _Row:
    """One reply being prepared: its source parts, then the segments sent to the speaker."""

    conversation_id: UUID
    message: OutboundMessage
    key: str
    parts: list[_Part]
    language: ReplyLanguage = SOURCE_LANGUAGE
    roman: bool = False
    """A chat reply in Bengali or Hindi written in Latin letters, as the customer types it."""
    turn_id: UUID | None = None
    segments: list[Segment] = field(default_factory=list)
    language_source: str = "default"
    """The rule that chose `language` (`reply_language_choice`)."""


def _str(meta: Mapping[str, object], name: str) -> str | None:
    value = meta.get(name)
    return value if isinstance(value, str) and value else None


def _valid_message_id(value: str | None) -> bool:
    if value is None:
        return False
    try:
        UUID(value)
    except ValueError:
        return False
    return True


class KafkaDelivery:
    """`ChannelDelivery` for one engine channel served by the Kafka platform."""

    def __init__(
        self,
        *,
        name: str,
        uow_factory: UnitOfWorkFactory,
        producer: RecordProducer,
        topic: str,
        clock: Clock,
        limits: ChannelLimits = PLATFORM_LIMITS,
        spoken: bool = False,
        speaker: ReplySpeaker | None = None,
        default_language: ReplyLanguage = "bn",
        menu_frames: Mapping[str, MenuFrames] | None = None,
        identifier_min_digits: int = 7,
    ) -> None:
        self._spoken = spoken
        """The channel is a phone call: replies are laid out to be heard, not read."""
        self._name = name
        self._uow_factory = uow_factory
        self._producer = producer
        self._topic = topic
        self._clock = clock
        self._limits = limits
        self._speaker = speaker
        """Says replies in the customer's language; None leaves every record as
        the source text, byte for byte."""
        self._default_language: ReplyLanguage = default_language
        self._frames: Mapping[str, MenuFrames] = menu_frames or {}
        self._identifier_min_digits = identifier_min_digits
        self._prepared: OrderedDict[str, _Prepared] = OrderedDict()
        self._preparing: dict[str, asyncio.Future[None]] = {}

    @property
    def name(self) -> str:
        return self._name

    async def prepare(self, replies: Sequence[tuple[UUID, OutboundMessage]]) -> None:
        """Say the texts of `replies` (conversation id, message with its outbox key) in each
        conversation's reply language and keep the checked result for `deliver`. Called by the
        outbox loop outside any unit of work, because it may wait on a model. Never raises:
        whatever goes wrong, `deliver` sends the source text. Two passes that see the same
        reply share one preparation, and a result (a fallback too) is kept, so a retry never
        pays for a second model call."""
        if self._speaker is None:
            return
        mine: list[tuple[UUID, OutboundMessage, str]] = []
        others: list[asyncio.Future[None]] = []
        for conversation_id, message in replies:
            key = message.delivery_key or _content_key(conversation_id, message)
            if key in self._prepared:
                continue
            running = self._preparing.get(key)
            if running is not None:
                others.append(running)
                continue
            self._preparing[key] = asyncio.get_running_loop().create_future()
            mine.append((conversation_id, message, key))
        try:
            prepared = await self._prepare(self._speaker, mine)
            for _, _, key in mine:
                self._keep(key, prepared.get(key, _Prepared((), ())))
        except Exception as error:  # the source text is sent, and stays the answer on a retry
            log.warning("speaking.prepare_failed", error=type(error).__name__)
            for conversation_id, _, key in mine:
                self._keep(key, _Prepared((), ()))
                self._report_unsaid(conversation_id, "error")
        finally:
            for _, _, key in mine:
                self._preparing.pop(key).set_result(None)
        if others:
            await asyncio.gather(*others)

    def _keep(self, key: str, prepared: _Prepared) -> None:
        self._prepared[key] = prepared
        while len(self._prepared) > _PREPARED_KEPT:
            self._prepared.popitem(last=False)

    def _answer_key(self, message: OutboundMessage, key: str) -> str:
        if self._spoken and message.voice_transfer_to is not None:
            return str(message.voice_transfer_turn_id or "")
        return key

    def _bound_turn_id(self, message: OutboundMessage) -> TurnId | None:
        if not self._spoken:
            return None
        if message.voice_transfer_to is not None and (
            message.voice_transfer_turn_id is not None or not message.asynchronous_voice_reply
        ):
            return None
        return message.voice_reply_turn_id

    async def _prepare(
        self, speaker: ReplySpeaker, replies: Sequence[tuple[UUID, OutboundMessage, str]]
    ) -> dict[str, _Prepared]:
        # An accepted language change applies to every message of its turn, not only to the
        # one that carries it (a second message would otherwise stay in the old language).
        accepted: dict[tuple[UUID, str], ReplyLanguage] = {}
        for conversation_id, message, key in replies:
            if message.reply_language is not None:
                answer_key = self._answer_key(message, key)
                accepted.setdefault(
                    (conversation_id, _answered(answer_key)), message.reply_language
                )
        rows: list[_Row] = []
        for conversation_id, message, key in replies:
            answer_key = self._answer_key(message, key)
            bound_turn_id = self._bound_turn_id(message)
            async with self._uow_factory() as uow:
                inbound, named, recent = await find_context(
                    uow,
                    ConversationId(conversation_id),
                    answer_key,
                    bound_turn_id=bound_turn_id,
                    require_bound_turn=self._spoken,
                )
                record = await uow.conversation_states.load(ConversationId(conversation_id))
            if inbound is None:
                self._report_unsaid(conversation_id, "no_inbound")
                continue
            language_turn = inbound
            if self._spoken and message.asynchronous_voice_reply:
                call_id = voice_call_id(inbound)
                latest = _latest_inbound(recent)
                if call_id is not None and latest is not None and voice_call_id(latest) == call_id:
                    language_turn = latest
            language, source = reply_language_choice(
                message,
                turn_language=accepted.get((conversation_id, _answered(answer_key))),
                inbound=language_turn,
                named=named,
                recent=recent,
                default=self._default_language,
                held=None if record is None else record.state.reply_language,
            )
            row = _Row(
                conversation_id=conversation_id,
                message=message,
                key=key,
                parts=self._source_parts(message),
                language=language,
                turn_id=inbound.turn_id,
                language_source=source,
            )
            row.roman = not self._spoken and typed_in_latin(row.language, inbound, named, recent)
            # English on a chat is the source text itself: no model call.
            if self._spoken or row.language != SOURCE_LANGUAGE:
                rows.append(row)
            else:
                self._report_unsaid(conversation_id, "source_language", row)
        groups: dict[tuple[UUID, ReplyLanguage, bool], list[_Row]] = {}
        for row in rows:
            groups.setdefault((row.conversation_id, row.language, row.roman), []).append(row)
        said = await asyncio.gather(*(self._speak(speaker, group) for group in groups.values()))
        prepared: dict[str, _Prepared] = {}
        for group, (spoken, duration_ms) in zip(groups.values(), said, strict=True):
            for row in group:
                prepared[row.key] = self._final(row, spoken.texts)
                self._report(row, spoken, prepared[row.key], duration_ms)
        return prepared

    async def _speak(self, speaker: ReplySpeaker, rows: Sequence[_Row]) -> tuple[Spoken, int]:
        """One request for the rows of one conversation in one language: what the speaker
        made of it, and how long it took in milliseconds."""
        segments: list[Segment] = []
        for row in rows:
            texts = self._spoken_segments(row) if self._spoken else self._chat_segments(row)
            row.segments = [
                replace(segment, id=str(len(segments) + index))
                for index, segment in enumerate(texts)
            ]
            segments.extend(row.segments)
        if not segments:
            return Spoken(), 0
        first = rows[0]
        clock = asyncio.get_running_loop()
        started = clock.time()
        spoken = await speaker.speak(
            SpeakRequest(
                conversation_id=first.conversation_id,
                turn_id=first.turn_id,
                language=first.language,
                spoken=self._spoken,
                roman=first.roman,
                segments=tuple(segments),
            )
        )
        return spoken, int((clock.time() - started) * 1000)

    def _report(self, row: _Row, spoken: Spoken, prepared: _Prepared, duration_ms: int) -> None:
        """One `speaking.reply` event for a prepared reply. No customer text and no reply
        text: ids, fixed words and counts only. `duration_ms` is the time of the request the
        reply was said in, which the replies of one conversation and language share."""
        ids = {segment.id for segment in row.segments}
        refused = [item for item in spoken.refused if item.id in ids]
        kinds = Counter(segment.kind for segment in row.segments)
        said = sum(1 for language in prepared.said if language is not None)
        if not row.segments:
            outcome = "source"
        elif said == len(prepared.parts) and not prepared.menu_fallback and not refused:
            outcome = "spoken"
        elif said or (
            not self._spoken
            and any(
                new.options != old.options
                for new, old in zip(prepared.parts, row.parts, strict=True)
            )
        ):
            outcome = "partial"
        elif refused and all(item.reason == "deadline" for item in refused):
            outcome = "timeout"
        else:
            outcome = "source"
        log.info(
            "speaking.reply",
            conversation_id=str(row.conversation_id),
            channel=self._name,
            channel_kind="voice" if self._spoken else "chat",
            language=row.language,
            language_source=row.language_source,
            roman=row.roman,
            outcome=outcome,
            cause=None if row.segments else "nothing_to_say",
            segments_text=kinds["text"],
            segments_label=kinds["label"],
            segments_description=kinds["description"],
            accepted=sum(1 for segment in row.segments if segment.id in spoken.texts),
            refused=len(refused),
            memo_hits=len(ids & spoken.memo_hits),
            labels_echoed=len(ids & spoken.echoed),
            refusals=[f"{item.kind}:{item.reason}" for item in refused],
            retry=spoken.retry,
            model_calls=spoken.calls,
            menu_fallback=prepared.menu_fallback,
            duration_ms=duration_ms,
        )

    def _report_unsaid(self, conversation_id: UUID, cause: str, row: _Row | None = None) -> None:
        """`speaking.reply` for a reply that no model was asked about: the step is off
        ("disabled"), the reply is in the source language on a chat ("source_language"),
        there is no inbound message to answer ("no_inbound"), or preparing failed ("error")."""
        log.info(
            "speaking.reply",
            conversation_id=str(conversation_id),
            channel=self._name,
            channel_kind="voice" if self._spoken else "chat",
            language=None if row is None else row.language,
            language_source=None if row is None else row.language_source,
            roman=False,
            outcome="disabled" if cause == "disabled" else "source",
            cause=cause,
            segments_text=0,
            segments_label=0,
            segments_description=0,
            accepted=0,
            refused=0,
            memo_hits=0,
            labels_echoed=0,
            refusals=[],
            retry=None,
            model_calls=0,
            menu_fallback=False,
            duration_ms=0,
        )

    def _chat_segments(self, row: _Row) -> list[Segment]:
        """A chat reply's texts, part by part: the text, then each option's title and row
        description, each with the limit the channel puts on it."""
        choices = {c.payload[: self._limits.option_id_max]: c for c in row.message.choices}
        buttons = len(row.message.choices) <= self._limits.max_buttons
        title_max = self._limits.button_title_max if buttons else self._limits.row_title_max
        segments: list[Segment] = []
        for part in row.parts:
            if part.text.strip():
                limit = self._limits.interactive_text_max if part.options else self._limits.text_max
                segments.append(Segment(id="", text=part.text, max_chars=limit))
            for option_id, title, description in part.options:
                choice = choices.get(option_id)
                # The full label reads better than one already cut to the title limit.
                label = title if choice is None else " ".join(choice.label.split())
                segments.append(Segment(id="", text=label, kind="label", max_chars=title_max))
                if description:
                    segments.append(
                        Segment(
                            id="",
                            text=description,
                            kind="description",
                            max_chars=self._limits.row_description_max,
                        )
                    )
        return segments

    def _spoken_segments(self, row: _Row) -> list[Segment]:
        """A phone reply's texts: what is said, then each option's label on its own. The menu
        line is never sent: it is put together in code (`MenuFrames`)."""
        if not row.parts:
            return []
        (source,) = row.parts
        text = source.text if source.transfer_to is not None else _spoken_text(row.message)
        segments = [Segment(id="", text=text)] if text else []
        if source.options:
            segments.extend(
                Segment(id="", text=spoken(choice.label), kind="label")
                for choice in row.message.choices
            )
        return segments

    def _final(self, row: _Row, said: Mapping[str, str]) -> _Prepared:
        texts = [said.get(segment.id) for segment in row.segments]
        if not row.parts:
            return _Prepared((), ())
        if self._spoken:
            return self._final_spoken(row, texts)
        parts: list[_Part] = []
        languages: list[ReplyLanguage] = []
        spoken_in: list[ReplyLanguage | None] = []
        menu_fallback = False
        answers = iter(texts)
        for part in row.parts:
            text_said = False
            text = part.text
            if part.text.strip():
                answer = next(answers)
                text_said = bool(answer)
                text = answer or part.text
            menu: list[tuple[str, str | None, str | None]] = []
            for option_id, _, description in part.options:
                new_title = next(answers)
                menu.append((option_id, new_title, next(answers) if description else None))
            # Never a half-translated menu: every title and description, or none.
            menu_said = all(
                title and (not source[2] or description)
                for (_, title, description), source in zip(menu, part.options, strict=True)
            )
            options = part.options
            if menu and menu_said:
                options = tuple(
                    (option_id, title or source[1], description or source[2])
                    for (option_id, title, description), source in zip(
                        menu, part.options, strict=True
                    )
                )
            elif menu:
                menu_fallback = True
                log.info(
                    "speaking.menu_fallback",
                    conversation_id=str(row.conversation_id),
                    channel=self._name,
                    language=row.language,
                    options=len(menu),
                    unsaid=sum(1 for _, title, _ in menu if not title),
                )
            parts.append(replace(part, text=text, options=options))
            whole = (text_said or not part.text.strip()) and menu_said
            languages.append(row.language if whole else SOURCE_LANGUAGE)
            spoken_in.append(row.language if text_said else None)
        return _Prepared(tuple(parts), tuple(languages), tuple(spoken_in), row.roman, menu_fallback)

    def _final_spoken(self, row: _Row, texts: Sequence[str | None]) -> _Prepared:
        """The phone reply in the reply language, or the source part (in the source language)
        unless every text of it came back and the language has menu frames: a menu is never
        half one language and half another."""
        (source,) = row.parts
        message = row.message
        frames = self._frames.get(row.language)
        said = [None if text is None else spoken(text) for text in texts]
        final: str | None = None
        if all(said):
            whole = [text for text in said if text is not None]
            intro = whole[0] if source.transfer_to is not None or _spoken_text(message) else ""
            labels = whole[1:] if intro else whole
            if source.options:
                if frames is not None:
                    final = frames.menu(intro, labels[:KEYPAD_OPTIONS], labels[KEYPAD_OPTIONS:])
            elif source.collect_digits is not None:
                if frames is not None:
                    final = f"{intro} {frames.keypad_hint}"
            else:
                final = intro
        if not final:
            return _Prepared((self._spaced(source, source.text),), (SOURCE_LANGUAGE,), (None,))
        return _Prepared((self._spaced(source, final),), (row.language,), (row.language,))

    def _spaced(self, source: _Part, text: str) -> _Part:
        return replace(
            source, text=space_identifiers(source.text, text, self._identifier_min_digits)
        )

    def _source_parts(self, message: OutboundMessage) -> list[_Part]:
        return plan_spoken_parts(message) if self._spoken else plan_parts(message, self._limits)

    def _final_parts(self, key: str, parts: list[_Part]) -> _Prepared:
        """What `deliver` sends when a speaker is set: the prepared parts, or the source parts
        (a phone call still hears identifiers digit by digit)."""
        prepared = self._prepared.get(key)
        if prepared is not None and len(prepared.parts) == len(parts):
            return prepared
        if self._spoken:
            parts = [self._spaced(part, part.text) for part in parts]
        return _Prepared(tuple(parts), (SOURCE_LANGUAGE,) * len(parts), (None,) * len(parts))

    async def deliver(self, conversation_id: UUID, message: OutboundMessage) -> DeliveryResult:
        key = message.delivery_key or _content_key(conversation_id, message)
        voice_transfer = self._spoken and message.voice_transfer_to is not None
        asynchronous = self._spoken and message.asynchronous_voice_reply
        bound_turn_id = self._bound_turn_id(message)
        async with self._uow_factory() as uow:
            inbound, named = await find_inbound(
                uow,
                ConversationId(conversation_id),
                self._answer_key(message, key),
                bound_turn_id=bound_turn_id,
                require_bound_turn=self._spoken,
            )
            now = self._clock.now()
            latest = (
                await uow.turns.last_inbound(ConversationId(conversation_id), until=now)
                if asynchronous and inbound is not None
                else None
            )
        # A retry must answer the original call even if the caller has since dialled again.
        if voice_transfer and inbound is None:
            return DeliveryFailed(
                error="voice transfer has no initiating inbound turn", retryable=False
            )
        if self._spoken and inbound is None:
            # A later inbound turn cannot safely identify which call an asynchronous reply was for.
            log.info("kafka.voice_reply_unbound", conversation_id=str(conversation_id))
            return Delivered()
        if inbound is None or (meta := inbound_meta(inbound)) is None:
            return DeliveryFailed(error="no inbound message to answer", retryable=False)
        user_id = _str(meta, "userId")
        if user_id is None:
            return DeliveryFailed(error="inbound message has no user id", retryable=False)
        in_reply_to = _str(meta, "messageId")
        call_id = voice_call_id(inbound) if self._spoken else None
        if voice_transfer or asynchronous:
            missing = None
            if not _valid_message_id(in_reply_to):
                missing = "inbound message id"
            elif call_id is None:
                missing = "call id"
            if missing is not None:
                if voice_transfer:
                    return DeliveryFailed(error=f"voice transfer has no {missing}", retryable=False)
                log.info("kafka.voice_reply_origin_missing", conversation_id=str(conversation_id))
                return Delivered()
        latest_call_id = voice_call_id(latest) if latest is not None else None
        if call_id is not None and latest_call_id not in (None, call_id):
            # The latest turn can disqualify the stored call, but cannot replace it as the anchor.
            log.info("kafka.voice_reply_superseded", conversation_id=str(conversation_id))
            return Delivered()
        correlation_id = _str(meta, "correlationId")
        language = customer_language(inbound) if named else None
        records: list[OutRecord] = []
        parts: Sequence[_Part] = self._source_parts(message)
        if voice_transfer and not parts:
            return DeliveryFailed(
                error="voice transfer has no speakable announcement", retryable=False
            )
        prepared: _Prepared | None = None
        if self._speaker is not None:
            prepared = self._final_parts(key, list(parts))
            parts = prepared.parts
        else:
            self._report_unsaid(conversation_id, "disabled")
        for index, part in enumerate(parts):
            said = prepared.said[index] if prepared is not None and prepared.said else None
            message_id = message_uuid(key, index)
            records.append(
                outbound_record(
                    message_id=message_id,
                    user_id=user_id,
                    in_reply_to=in_reply_to,
                    correlation_id=correlation_id,
                    text=part.text,
                    options=list(part.options),
                    created_at=now,
                    event_id=uuid5(_NAMESPACE, f"event:{message_id}"),
                    collect_digits=part.collect_digits,
                    end_call=part.end_call,
                    customer_language=language,
                    reply_language=message.reply_language,
                    conversation_id=conversation_id,
                    attachments=message.attachments if index == 0 else (),
                    voice_transfer_to=part.transfer_to,
                    voice_language=(
                        VOICE_LOCALES[prepared.languages[index]]
                        if self._spoken and prepared is not None
                        else None
                    ),
                    said_language=said,
                    said_script=(
                        LATIN_SCRIPT
                        if prepared is not None
                        and prepared.roman
                        and said is not None
                        and said != SOURCE_LANGUAGE
                        else None
                    ),
                )
            )
        message_id = message_uuid(key, 0)
        if call_id is not None and records:
            return await self._deliver_voice(
                inbound.tenant_id,
                call_id,
                message_id,
                records,
                is_transfer=voice_transfer,
            )
        return await self._send(records, message_id)

    async def _deliver_voice(
        self,
        tenant_id: str,
        call_id: str,
        message_id: UUID,
        records: Sequence[OutRecord],
        *,
        is_transfer: bool,
    ) -> DeliveryResult:
        async with self._uow_factory() as uow:
            outbox = uow.outbox
            if not await outbox.try_lock_voice_delivery(tenant_id, call_id):
                return DeliveryFailed(error="another reply is being sent for this call")
            winner = await outbox.voice_terminal_reply(tenant_id, call_id)
            if winner is not None and (winner != message_id or not is_transfer):
                log.info("kafka.voice_reply_suppressed", message_id=str(message_id))
                return Delivered()
            if not is_transfer:
                # A goodbye can be interrupted. Hold the lock through the send so a transfer
                # cannot overtake it, and leave the call eligible for later replies.
                return await self._send(records, message_id)
            if winner is None:
                await outbox.save_voice_terminal_reply(tenant_id, call_id, message_id)
            # Save the winner before publish so a crash cannot change the last reply.
            await uow.commit()
        return await self._send(records, message_id)

    async def _send(self, records: Sequence[OutRecord], message_id: UUID) -> DeliveryResult:
        try:
            for record in records:
                await self._producer.send(
                    self._topic, key=record.key, value=record.body, headers=record.headers
                )
        except Exception as error:  # broker down: the outbox retries the same ids
            log.warning("kafka.send_failed", error=type(error).__name__)
            return DeliveryFailed(error=f"send failed: {type(error).__name__}")
        return Delivered(provider_msg_id=str(message_id))


def _content_key(conversation_id: UUID, message: OutboundMessage) -> str:
    content = json.dumps(message.model_dump(mode="json"), sort_keys=True)
    return f"{conversation_id}:{uuid5(_NAMESPACE, content)}"


class KafkaContactPhonePublisher:
    """Publishes `session.mobile_number_updated` for a conversation of the web channel (the
    platform ignores a repeat; WhatsApp and voice sessions keep their channel's number)."""

    def __init__(
        self,
        *,
        web_channel: str,
        uow_factory: UnitOfWorkFactory,
        producer: RecordProducer,
        topic: str,
    ) -> None:
        self._web_channel = web_channel
        self._uow_factory = uow_factory
        self._producer = producer
        self._topic = topic

    async def publish(self, conversation_id: UUID, mobile: str) -> DeliveryResult:
        async with self._uow_factory() as uow:
            conversation = await uow.conversations.get(ConversationId(conversation_id))
            if conversation is None or conversation.channel != self._web_channel:
                return Delivered()
            inbound, _ = await find_inbound(uow, conversation.conversation_id, None)
        meta = None if inbound is None else inbound_meta(inbound)
        session_id = None if meta is None else _str(meta, "sessionId")
        user_id = None if meta is None else _str(meta, "userId")
        if meta is None or session_id is None or user_id is None:
            log.warning("kafka.phone_without_session")
            return Delivered()
        record = session_mobile_record(
            session_id=session_id,
            user_id=user_id,
            mobile_number=mobile,
            correlation_id=_str(meta, "correlationId"),
            event_id=uuid5(_NAMESPACE, f"phone:{session_id}:{mobile}"),
        )
        try:
            await self._producer.send(
                self._topic, key=record.key, value=record.body, headers=record.headers
            )
        except Exception as error:
            log.warning("kafka.send_failed", error=type(error).__name__)
            return DeliveryFailed(error=f"send failed: {type(error).__name__}")
        return Delivered()
