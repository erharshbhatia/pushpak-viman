"""The speaking step: an already composed reply, said in the customer's language.

The graph, templates and validator decide what a reply says; this step only restates that
wording in Bengali, Hindi or English. One structured model call (tier `speaking`, purpose
`TRANSLATION`) returns a text per segment, and a deterministic gate decides, segment by
segment, whether the text may replace the source: every number, identifier, link and quoted
text of the source must be there, in the right script and a plausible length. A segment that
fails, a failed or slow call, and a missing key all leave the source text in place, so the
customer is never told less than the engine composed. The gate proves numbers, identifiers,
month names, am/pm, links and script; it cannot prove meaning, or which number belongs to
which fact.

A chat reply gets at most one further call inside its deadline: the same request
again after a call that failed or was too slow, or the option labels alone when one came back
longer than its limit or exactly as it was written although it has an ordinary word (and the
line under an option when it came back longer than its limit). A phone reply gets one attempt.

`ReplySpeaker` is the port a channel delivery calls; `ModelReplySpeaker` is the model-backed
one, `NoReplySpeaker` says nothing. Texts are never logged.
"""

import asyncio
import hashlib
import json
import re
import unicodedata
from collections import Counter, OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from ruamel.yaml import YAML

from engine.domain.language import ReplyLanguage, fold_digits
from engine.domain.model_call import ModelPurpose
from engine.models.port import (
    ModelCallScope,
    ModelClient,
    ModelFailure,
    ModelResult,
    StructuredRequest,
    TextPart,
)
from engine.models.prompts import ENGINE_SYSTEM_PROMPT
from engine.models.tiers import Tier
from engine.observability.logging import get_logger
from engine.response.speaking_calendar import is_month_name, same_day_halves, same_months
from engine.response.speaking_prompt import SPEAKING_PROMPT_VERSION, speaking_instructions

log = get_logger(__name__)

type SegmentKind = Literal["text", "label", "description"]
"""A message text, the short label of an option, or the one line under an option in a list.
A label and a description must fit their limit and may be worded more briefly to do so."""

BATCH_CHARS = 1500
"""Source characters per model call, the figure measured for Indic output in the builder's
translation (`application/builder/translation.py`): the answer then fits the tier's output
budget. More segments go in parallel calls; one segment above it is not sent."""
MEMO_SIZE = 4096
SCRIPT_SHARE = 0.3
"""On a text of `SCRIPT_WORDS` or more source words, the least share of its words that must
be in the target script (one stray character in an English sentence is not a translation).
Counted in words, not letters: Indic vowel signs are not letters, and the words kept in Latin
letters are long."""
SCRIPT_WORDS = 4
SHORTEST_SHARE = 0.3
SHORT_SOURCE = 40
MIN_ATTEMPT_S = 1.0
"""A further call is not started with less of the deadline left than this."""
LABEL_RETRY_REF = "labels"
"""Added to the prompt ref of the call that asks for option labels again."""

_BENGALI = (0x0980, 0x09FF)
_DEVANAGARI = (0x0900, 0x097F)
_BLOCKS: dict[str, tuple[int, int]] = {"bn": _BENGALI, "hi": _DEVANAGARI}


@dataclass(frozen=True, slots=True, kw_only=True)
class Segment:
    """One piece of a reply to say: a message text, the short label of an option, or the
    line under an option."""

    id: str
    text: str
    kind: SegmentKind = "text"
    max_chars: int | None = None
    """The channel's limit for this piece; a longer answer is refused."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SpeakRequest:
    conversation_id: UUID
    turn_id: UUID | None
    """The inbound turn the reply answers, for the model-call audit row."""
    language: ReplyLanguage
    spoken: bool
    """The reply is heard on a phone call, not read."""
    roman: bool = False
    """The customer types this language (Bengali or Hindi) in Latin letters, so the reply is
    written that way too. Chat only: a spoken reply is always in the language's own script,
    which the text-to-speech voice needs."""
    segments: tuple[Segment, ...]


@dataclass(frozen=True, slots=True)
class Refused:
    """A segment that keeps its source text, and why. `reason` is a fixed word, safe to log:
    a check of the gate ("length", "numbers", "codes", "dates", "times", "links", "quoted",
    "script"), "echo" (an option label handed back as written, with no call left to ask
    again), "unanswered", "repeated", "too_long" (never sent), "deadline", or the kind of a
    failed call."""

    id: str
    kind: SegmentKind
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Spoken:
    """What a speaker made of one request. It holds no customer text besides `texts`, so
    everything else may be logged."""

    texts: Mapping[str, str] = field(default_factory=dict)
    """The accepted text per segment id. An id that is missing keeps its source text."""
    memo_hits: frozenset[str] = frozenset()
    """The ids answered from the memo, without a call."""
    echoed: frozenset[str] = frozenset()
    """The option labels sent as written although they have an ordinary word: the model
    handed them back when asked again (a name, or a word it would not translate)."""
    refused: tuple[Refused, ...] = ()
    calls: int = 0
    retry: str | None = None
    """Why a further call was made: "labels", "deadline" or the kind of the failed call
    (joined with "+" when a request of several calls had more than one cause)."""
    timed_out: bool = False
    """A call had not answered when the deadline of its attempt passed."""


class ReplySpeaker(Protocol):
    """Says the segments of a reply in a language. Never raises for model behaviour."""

    async def speak(self, request: SpeakRequest) -> Spoken: ...

    async def aclose(self) -> None: ...


class NoReplySpeaker:
    async def speak(self, request: SpeakRequest) -> Spoken:
        return Spoken()

    async def aclose(self) -> None:
        return None


# --- configuration ---------------------------------------------------------------------------


class _Config(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class MenuFrames(_Config):
    """How a phone menu is put together in one language. Code fills the frames with the option
    labels and their keys, so the key a caller hears is always the option's position."""

    item: str
    """One keyed option; holds `{key}` and `{label}`."""
    lead: str = ""
    more: str = ""
    """Before the options that have no key (more than nine)."""
    separator: str = ", "
    stop: str = "."
    keypad_hint: str
    """Said after a question whose answer may be keyed in."""
    choose: str
    """Said when the reply has options and no text of its own."""

    @field_validator("item")
    @classmethod
    def _has_both_fields(cls, value: str) -> str:
        if "{key}" not in value or "{label}" not in value:
            raise ValueError("a menu item frame needs {key} and {label}")
        return value

    def menu(self, intro: str, keyed: Sequence[str], rest: Sequence[str]) -> str:
        """The spoken menu: the intro, each keyed label with its key (1, 2, ...), then the
        labels that can only be said."""
        options = self.lead + self.separator.join(
            self.item.format(key=number, label=label) for number, label in enumerate(keyed, start=1)
        )
        if rest:
            options += f"{self.stop} {self.more}" + self.separator.join(rest)
        return f"{intro or self.choose} {options}{self.stop}"


class SpeakingStyle(_Config):
    voice: tuple[str, ...] = ()
    chat: tuple[str, ...] = ()
    chat_latin: tuple[str, ...] = ()
    """For a chat reply in Bengali or Hindi written in Latin letters: the same guidance with
    its examples in Latin letters, because an example in the language's own script pulls
    that script into the answer. Empty: the `chat` lines are used."""

    def lines(self, *, spoken: bool, roman: bool) -> tuple[str, ...]:
        if spoken:
            return self.voice
        return self.chat_latin if roman and self.chat_latin else self.chat


class SpeakingProfile(_Config):
    """Tenant wording of the speaking step, from `config/conversation/speaking.yaml`."""

    version: int = Field(default=1, ge=1)
    """Bump when `keep_latin` or `style` changes: it is part of the prompt ref and of the
    memo key, so answers made under older wording are not reused."""
    keep_latin: tuple[str, ...] = ()
    """Words said in English inside the other languages. An option label made only of these
    (and of names, codes and numbers) is expected to come back as written."""
    keep_latin_chat: tuple[str, ...] | None = None
    """The list for a chat reply written in the language's own script, when it differs: there
    a borrowed word that is not listed is written in that script, so a short list of names
    and abbreviations gives the borrowed words in the customer's script. None: `keep_latin`."""
    style: SpeakingStyle = SpeakingStyle()
    menu: dict[str, MenuFrames] = Field(default_factory=dict)
    identifier_min_digits: int = Field(default=7, ge=2)
    """A run of at least this many digits is read out digit by digit on a phone call."""

    @property
    def prompt_ref(self) -> str:
        return f"{SPEAKING_PROMPT_VERSION}+profile{self.version}"

    def kept(self, *, spoken: bool, roman: bool) -> tuple[str, ...]:
        """The words left in Latin letters for one kind of reply: `keep_latin_chat` for a
        chat reply in the language's own script when it is set, `keep_latin` otherwise."""
        if spoken or roman or self.keep_latin_chat is None:
            return self.keep_latin
        return self.keep_latin_chat

    def kept_words(self, *, spoken: bool, roman: bool) -> frozenset[str]:
        """Every word of `kept`, case-folded."""
        return frozenset(
            word.casefold()
            for entry in self.kept(spoken=spoken, roman=roman)
            for word in _TOKEN.findall(entry)
        )


_TOKEN = re.compile(r"[A-Za-z0-9]+")
# Latin-letter tokens that no language says its own way: currency and clock marks.
_MARKS = frozenset({"rs", "inr", "am", "pm"})


def translatable(text: str, kept: frozenset[str] = frozenset()) -> bool:
    """Whether `text` (an option label) has an ordinary word that Bengali or Hindi says its
    own way: a word of Latin letters, all lower case or with one capital first letter, that
    is not in `kept`, not a month name and not a currency or clock mark. Words in capitals
    ("PDF"), with an inner capital ("WhatsApp") or with a digit ("A12") are names and codes.
    A person's or a place's name looks like an ordinary word; that is why a label that fails
    this test is asked again once and then accepted as written."""
    for word in _TOKEN.findall(text):
        if len(word) < 2 or not word.isalpha() or not (word.islower() or word.istitle()):
            continue
        folded = word.casefold()
        if folded in kept or folded in _MARKS or is_month_name(word):
            continue
        return True
    return False


def same_wording(source: str, text: str) -> bool:
    """Whether `text` is `source` handed back: the same but for spacing and case."""
    return " ".join(text.split()).casefold() == " ".join(source.split()).casefold()


def load_speaking_profile(path: Path) -> SpeakingProfile:
    """Parse a speaking profile; raises on a malformed file (a startup fault)."""
    data = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    return SpeakingProfile.model_validate(data or {})


# --- the model's answer ----------------------------------------------------------------------


class SpokenSegment(BaseModel):
    id: str
    text: str
    shorter: list[str] = Field(default_factory=list)
    """For an option label with a limit: shorter wordings of the same choice, tried in
    order when `text` is over the limit."""


class SpokenReply(BaseModel):
    """What the model returns: one text per segment id."""

    segments: list[SpokenSegment] = Field(default_factory=list)


# --- the deterministic gate (pure) -----------------------------------------------------------

_GROUPING = re.compile(r"(?<=\d),(?=\d)")
_NUMERAL = re.compile(r"\d+(?:\.\d+)?")
_LINK = re.compile(r"https?://[^\s<>\"']+|www\.[^\s<>\"']+|[\w.+-]+@[\w-]+\.[\w.-]+")
_LINK_TAIL = ".,;:!?)\u0964"
_QUOTED = re.compile(
    r'"([^"\n]+)"'
    r"|\u201c([^\u201d\n]+)\u201d"
    # A single quote opens only after a space (or at the start) and closes only before a
    # space, punctuation or the end, so an apostrophe ("customer's", "don't") is not a quote.
    r"|(?:(?<=[\s(])|^)['\u2018]([^'\u2018\u2019\n]+)['\u2019](?=[\s.,;:!?)\u0964]|$)",
    re.MULTILINE,
)


def numerals(text: str) -> Counter[str]:
    """Every number in `text` as an exact digit string (digits of other scripts folded,
    thousands commas dropped). Not normalised any further: `0340123` and `340123` differ, as
    an identifier that lost its leading zero is another identifier."""
    return Counter(_NUMERAL.findall(_GROUPING.sub("", fold_digits(text))))


_CODE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*(?![A-Za-z0-9])")
CODE_MIN_CHARS = 4
# Not identifiers: an ordinal or a clock time ("27th", "5pm": numbers), and a number joined
# to an ordinary lower-case word ("11-digit", "24-hour"), which a language says its own way.
_NOT_A_CODE = re.compile(r"\d+(?:st|nd|rd|th|[ap]m)|\d+(?:-[a-z]{2,})+")


def codes(text: str) -> Counter[str]:
    """Identifiers that mix letters and digits ("AB12345", "SR-2041"), in capitals. Only
    Latin letters, digits and hyphens make one, and what stands before or after it does not
    matter, so "AB12345-এর" and "ছাপা AB12345" hold the same code. The digits of
    "11-digit" or "27th" are checked as numbers (`numerals`), not here."""
    found: Counter[str] = Counter()
    for match in _CODE.finditer(fold_digits(text)):
        word = match.group(0)
        if len(word) < CODE_MIN_CHARS or _NOT_A_CODE.fullmatch(word):
            continue
        if any(char.isdigit() for char in word) and any(char.isalpha() for char in word):
            found[word.upper()] += 1
    return found


def links(text: str) -> Counter[str]:
    """Web links and e-mail addresses, without the sentence punctuation after them."""
    return Counter(match.rstrip(_LINK_TAIL) for match in _LINK.findall(text))


def quoted(text: str) -> Counter[str]:
    """Texts inside quotation marks: double, curly, or a single quote used as a quote."""
    found: Counter[str] = Counter()
    for match in _QUOTED.finditer(text):
        content = " ".join(next(group for group in match.groups() if group is not None).split())
        if content:
            found[content] += 1
    return found


def _letters(text: str) -> list[str]:
    return [char for char in text if unicodedata.category(char).startswith("L")]


def _in_block(char: str, block: tuple[int, int]) -> bool:
    return block[0] <= ord(char) <= block[1]


def _writes(text: str, block: tuple[int, int]) -> bool:
    """Whether `text` has a letter or vowel sign of the block (its punctuation, such as the
    danda both scripts share, does not count)."""
    return any(_in_block(char, block) and unicodedata.category(char)[0] in "LM" for char in text)


_LATIN_END = 0x024F


def _foreign_letters(text: str, own: tuple[int, int] | None) -> bool:
    """Whether `text` has a letter that is neither Latin nor of the `own` block: a stray
    Arabic or Cyrillic letter inside a Bengali word is a model slip, not wording."""
    return any(
        ord(char) > _LATIN_END and not (own is not None and _in_block(char, own))
        for char in _letters(text)
    )


def in_script(
    source: str,
    text: str,
    language: ReplyLanguage,
    kind: SegmentKind,
    *,
    roman: bool = False,
    kept: frozenset[str] = frozenset(),
) -> bool:
    """Whether `text` is written as `language` is: English in neither Indic script; Bengali
    and Hindi in their own script and never in the other's, with enough of it on a longer
    text. A short text or a label the model left exactly as it was (a name, a word kept in
    Latin letters) passes, as does a source with no letters at all, and a label written
    only in the words of `kept`, codes and numbers (the listed words in the language's
    order).

    With `roman` (Bengali or Hindi typed in Latin letters) the text holds no Indic script at
    all, and a longer text must not be the English source handed back unchanged. That the
    Latin letters spell Bengali or Hindi, not English, is not something letters can show."""
    own_block = None if language == "en" or roman else _BLOCKS[language]
    if _foreign_letters(text, own_block) and not _foreign_letters(source, None):
        return False
    if language == "en":
        return not any(_writes(text, block) for block in _BLOCKS.values())
    if roman:
        if any(_writes(text, block) for block in _BLOCKS.values()):
            return False
        return (
            not same_wording(source, text) or kind == "label" or len(source.split()) < SCRIPT_WORDS
        )
    own = _BLOCKS[language]
    if any(_writes(text, block) for code, block in _BLOCKS.items() if code != language):
        return False
    words = len(source.split())
    short = kind == "label" or words < SCRIPT_WORDS
    worded = [word for word in text.split() if _letters(word) and not _LINK.search(word)]
    native = [word for word in worded if _writes(word, own)]
    if not native:
        if not _letters(source) or (short and same_wording(source, text)):
            return True
        return kind == "label" and bool(kept) and not translatable(text, kept)
    return short or len(native) >= SCRIPT_SHARE * len(worded)


def plausible_length(source: str, text: str, max_chars: int | None) -> bool:
    """`max_chars` is counted in Unicode code points, as the channels count: each vowel sign
    and each joined consonant of an Indic word is one."""
    if not text.strip():
        return False
    if max_chars is not None and len(text) > max_chars:
        return False
    if len(text) > 3 * len(source) + SHORT_SOURCE:
        return False
    return len(source) < SHORT_SOURCE or len(text) >= SHORTEST_SHARE * len(source)


def refusal(
    segment: Segment,
    text: str,
    language: ReplyLanguage,
    *,
    roman: bool = False,
    kept: frozenset[str] = frozenset(),
) -> str | None:
    """Why `text` may not replace the segment's source text, or None when it may. The reason
    is a fixed word, safe to log."""
    source = segment.text
    if not plausible_length(source, text, segment.max_chars):
        return "length"
    if numerals(text) != numerals(source):
        return "numbers"
    if codes(text) != codes(source):
        return "codes"
    if not same_months(source, text):
        return "dates"
    if not same_day_halves(source, text):
        return "times"
    if links(text) != links(source):
        return "links"
    if any(text.count(content) < count for content, count in quoted(source).items()):
        return "quoted"
    if not in_script(source, text, language, segment.kind, roman=roman, kept=kept):
        return "script"
    return None


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the gate makes of the answer for one segment."""

    segment: Segment
    text: str | None = None
    """The answer, when it may replace the source text (or, with `again`, what came back)."""
    reason: str | None = None
    """Why it may not (`refusal`, "unanswered", "repeated"), or why to ask again."""
    again: bool = False
    """Worth one more call: an option label or description that came back over its limit
    ("length"), or a label handed back as written although it has an ordinary word
    ("echo")."""


def judged(
    segments: Sequence[Segment],
    answer: SpokenReply,
    language: ReplyLanguage,
    *,
    roman: bool = False,
    kept: frozenset[str] = frozenset(),
) -> list[Verdict]:
    """The gate's verdict per segment. A segment answered twice, or not at all, is refused;
    an answer for an id that was not asked is ignored. Digits of other scripts in an answer
    are folded to 0-9. An option label is marked `again` when a shorter or a translated
    wording can be asked for, and a description when it is over its limit; English is the
    source language, so there a label handed back as written is simply right."""
    answers = Counter(item.id for item in answer.segments)
    by_id = {item.id: item.text for item in answer.segments}
    shorter_by_id = {item.id: item.shorter for item in answer.segments}
    verdicts: list[Verdict] = []
    for segment in segments:
        if answers[segment.id] != 1:
            missing = "unanswered" if answers[segment.id] == 0 else "repeated"
            verdicts.append(Verdict(segment, reason=missing))
            continue
        text = fold_digits(by_id[segment.id].strip())
        reason = refusal(segment, text, language, roman=roman, kept=kept)
        label = segment.kind == "label"
        over = segment.max_chars is not None and len(text) > segment.max_chars
        fits_briefer = label or (segment.kind == "description" and over)
        if fits_briefer and reason == "length" and text:
            # The model counts characters badly, so it may offer shorter wordings as well.
            fits = next(
                (
                    shorter
                    for item in shorter_by_id[segment.id]
                    if (shorter := fold_digits(item.strip()))
                    and refusal(segment, shorter, language, roman=roman, kept=kept) is None
                    and not same_wording(segment.text, shorter)
                ),
                None,
            )
            if fits is not None:
                verdicts.append(Verdict(segment, fits))
            else:
                verdicts.append(Verdict(segment, text, "length", again=True))
        elif reason is not None:
            verdicts.append(Verdict(segment, reason=reason))
        elif (
            label
            and language != "en"
            and same_wording(segment.text, text)
            and translatable(segment.text, kept)
        ):
            verdicts.append(Verdict(segment, text, "echo", again=True))
        else:
            verdicts.append(Verdict(segment, text))
    return verdicts


def accepted(
    segments: Sequence[Segment],
    answer: SpokenReply,
    language: ReplyLanguage,
    *,
    roman: bool = False,
    kept: frozenset[str] = frozenset(),
) -> dict[str, str]:
    """The answers that pass the gate outright, by segment id (`judged`; a label that is
    worth asking again is not among them)."""
    kept_texts: dict[str, str] = {}
    for verdict in judged(segments, answer, language, roman=roman, kept=kept):
        if verdict.text is not None and not verdict.again:
            kept_texts[verdict.segment.id] = verdict.text
        else:
            _fallback(verdict.reason or "refused", language, verdict.segment.kind)
    return kept_texts


def _fallback(reason: str, language: str, kind: str | None = None) -> None:
    log.info("speaking.fallback", reason=reason, language=language, kind=kind)


# --- the model-backed speaker ----------------------------------------------------------------


def batches(segments: Sequence[Segment], limit: int = BATCH_CHARS) -> list[list[Segment]]:
    """`segments` in order, in groups of at most `limit` source characters each."""
    groups: list[list[Segment]] = []
    size = 0
    for segment in segments:
        if not groups or size + len(segment.text) > limit:
            groups.append([])
            size = 0
        groups[-1].append(segment)
        size += len(segment.text)
    return groups


@dataclass(frozen=True, slots=True)
class FurtherCall:
    """One call of the further round: a batch to ask again as it was, or (with `labels`) the
    option labels and descriptions to ask again together with what was wrong with each."""

    segments: tuple[Segment, ...]
    labels: tuple[Verdict, ...] = ()
    why: str = LABEL_RETRY_REF
    """Why it is made: the fixed word for the call that gave no answer, or "labels"."""


class Round:
    """The bookkeeping of one request, with no I/O: answers go in, the texts, the
    refusals and the calls still worth making come out. `ModelReplySpeaker` drives it with a
    model's answers; a test drives it with written ones.

    In order: `known` for a text from the memo, `refuse` for one that is never sent, `first`
    per answered or unanswered batch, then either `close` (no further call can be made) or
    `further` and, per call it lists, `second`. `remember` is called for a text only once it
    is decided, so a label that is asked again is never remembered before that."""

    def __init__(
        self,
        request: SpeakRequest,
        *,
        roman: bool,
        kept: frozenset[str] = frozenset(),
        remember: Callable[[Segment, str], None] | None = None,
    ) -> None:
        self._request = request
        self._roman = roman
        self._kept = kept
        self._remember = remember
        self._texts: dict[str, str] = {}
        self._memo_hits: set[str] = set()
        self._echoed: set[str] = set()
        self._refused: list[Refused] = []
        self._retry: list[str] = []
        self._timed_out = False
        self._unanswered: list[tuple[tuple[Segment, ...], str]] = []
        self._labels: list[Verdict] = []
        self.calls = 0

    def known(self, segment: Segment, text: str) -> None:
        self._texts[segment.id] = text
        self._memo_hits.add(segment.id)

    def as_written(self, segment: Segment) -> None:
        """A label with nothing to translate keeps its source wording, with no call."""
        self._texts[segment.id] = " ".join(segment.text.split())

    def refuse(self, segment: Segment, reason: str) -> None:
        self._refused.append(Refused(segment.id, segment.kind, reason))
        _fallback(reason, self._request.language, segment.kind)

    def first(self, batch: Sequence[Segment], answer: SpokenReply | str) -> None:
        """The first call's answer for `batch`, or the fixed word for why there is none."""
        self.calls += 1
        if isinstance(answer, str):
            self._unanswered.append((tuple(batch), answer))
        else:
            self._labels += self._settle(batch, answer)

    def further(self) -> list[FurtherCall]:
        """The calls of the one further round: each unanswered batch again, and one call for
        all the labels and descriptions worth asking again. Never a third round: a label of
        a batch that is answered only in this round is not asked again."""
        calls = [FurtherCall(batch, why=reason) for batch, reason in self._unanswered]
        if self._labels:
            segments = tuple(verdict.segment for verdict in self._labels)
            calls.append(FurtherCall(segments, tuple(self._labels)))
        self._retry += [call.why for call in calls]
        return calls

    def second(self, call: FurtherCall, answer: SpokenReply | str) -> None:
        """The answer to one call of the further round. It decides: a label still handed
        back as written is sent that way (it may be a name) but not remembered, so the next
        reply asks afresh; a label or description still over its limit, and everything of a
        call that gave no answer, is refused."""
        self.calls += 1
        if isinstance(answer, str):
            self._timed_out = self._timed_out or answer == "deadline"
            if call.labels:
                self._give_up(call.labels)
            else:
                for segment in call.segments:
                    self.refuse(segment, answer)
        elif call.labels:
            # Only a label that was handed back as written both times is sent as written.
            echoed = {verdict.segment.id for verdict in call.labels if verdict.reason == "echo"}
            for verdict in self._settle(call.segments, answer):
                if verdict.reason == "echo" and verdict.segment.id in echoed and verdict.text:
                    self._texts[verdict.segment.id] = verdict.text
                    self._echoed.add(verdict.segment.id)
                else:
                    self.refuse(verdict.segment, verdict.reason or "refused")
        else:
            self._give_up(self._settle(call.segments, answer))

    def close(self) -> None:
        """No further call is made (a phone call, or the deadline is nearly spent)."""
        for batch, reason in self._unanswered:
            self._timed_out = self._timed_out or reason == "deadline"
            for segment in batch:
                self.refuse(segment, reason)
        self._give_up(self._labels)

    def spoken(self) -> Spoken:
        return Spoken(
            texts=dict(self._texts),
            memo_hits=frozenset(self._memo_hits),
            echoed=frozenset(self._echoed),
            refused=tuple(self._refused),
            calls=self.calls,
            retry="+".join(dict.fromkeys(self._retry)) or None,
            timed_out=self._timed_out,
        )

    def _accept(self, segment: Segment, text: str) -> None:
        self._texts[segment.id] = text
        if self._remember is not None:
            self._remember(segment, text)

    def _settle(self, batch: Sequence[Segment], answer: SpokenReply) -> list[Verdict]:
        """Take the accepted texts (and remember them), note the refused ones, and return
        the labels that are worth one more call."""
        again: list[Verdict] = []
        verdicts = judged(batch, answer, self._request.language, roman=self._roman, kept=self._kept)
        for verdict in verdicts:
            if verdict.again:
                again.append(verdict)
            elif verdict.text is None:
                self.refuse(verdict.segment, verdict.reason or "refused")
            else:
                self._accept(verdict.segment, verdict.text)
        return again

    def _give_up(self, labels: Sequence[Verdict]) -> None:
        """Labels and descriptions that could not be asked again, or whose second call gave
        no answer. On a chat they are refused and nothing is remembered, so the next reply
        asks afresh (the delivery then keeps the whole menu in the source language). A phone
        call has no further call: a label handed back as written is said as it is and
        remembered, as a name would be, so the caller hears the reply in their language and
        a later reply with that label waits for no model."""
        for verdict in labels:
            if self._request.spoken and verdict.reason == "echo" and verdict.text is not None:
                self._accept(verdict.segment, verdict.text)
                self._echoed.add(verdict.segment.id)
            else:
                self.refuse(verdict.segment, verdict.reason or "refused")


class ModelReplySpeaker:
    """`ReplySpeaker` on the `ModelClient` port.

    An accepted text is remembered in this process by its source text, language, channel and
    kind, so a fixed prompt or a menu label is said once and a redelivery gets the same
    wording. A call that passes the deadline of its attempt is not cancelled: the caller
    moves on, and the call finishes in the background so its `model_call` audit row is still
    written (`aclose` waits for those). Its answer is not wasted: it goes through the gate
    and into the memo, so the next reply with that text is said without a call.

    A chat request has `timeout_s` in all and `attempt_timeout_s` per call, and gets at most
    one further round of calls inside that: a batch that failed or was too slow
    is asked again, and the option labels that came back too long, or as written although
    they have an ordinary word, and the descriptions that came back too long, are asked
    again together with their limits. A label is remembered only once that is decided, and
    never when it was handed back as written both times. A phone request (`spoken`) gets
    one attempt of `spoken_timeout_s`: a caller must not sit in silence."""

    def __init__(
        self,
        *,
        client: ModelClient,
        profile: SpeakingProfile,
        tenant_id: str,
        timeout_s: float = 8.0,
        attempt_timeout_s: float = 4.0,
        spoken_timeout_s: float = 3.0,
        min_attempt_s: float = MIN_ATTEMPT_S,
        memo_size: int = MEMO_SIZE,
    ) -> None:
        self._client = client
        self._profile = profile
        self._tenant_id = tenant_id
        self._timeout_s = timeout_s
        self._attempt_timeout_s = attempt_timeout_s
        self._spoken_timeout_s = spoken_timeout_s
        self._min_attempt_s = min_attempt_s
        self._memo: OrderedDict[tuple[str, ...], str] = OrderedDict()
        self._memo_size = memo_size
        self._running: set[asyncio.Future[ModelResult[SpokenReply]]] = set()

    async def speak(self, request: SpeakRequest) -> Spoken:
        clock = asyncio.get_running_loop()
        budget = self._spoken_timeout_s if request.spoken else self._timeout_s
        attempt = budget if request.spoken else min(self._attempt_timeout_s, budget)
        ends = clock.time() + budget
        state = Round(
            request,
            roman=self._roman(request),
            kept=self._kept(request),
            remember=lambda segment, text: self._remember(request, segment, text),
        )
        ask: list[Segment] = []
        for segment in request.segments:
            known = self._remembered(request, segment)
            if known is not None:
                state.known(segment, known)
            elif self._stays(request, segment):
                state.as_written(segment)
            elif len(segment.text) > BATCH_CHARS:
                state.refuse(segment, "too_long")
            elif segment.text.strip():
                ask.append(segment)
        groups = batches(ask)
        answers = await asyncio.gather(*(self._ask(request, batch, attempt) for batch in groups))
        for batch, answer in zip(groups, answers, strict=True):
            state.first(batch, answer)
        left = ends - clock.time()
        if request.spoken or left < self._min_attempt_s:
            state.close()
            return state.spoken()
        calls = state.further()
        second = await asyncio.gather(
            *(
                self._ask(request, call.segments, min(attempt, left), labels=call.labels)
                for call in calls
            )
        )
        for call, answer in zip(calls, second, strict=True):
            state.second(call, answer)
        return state.spoken()

    async def aclose(self) -> None:
        """Wait for calls that outlived their deadline, so each is audited."""
        if self._running:
            await asyncio.gather(*self._running, return_exceptions=True)

    async def _ask(
        self,
        request: SpeakRequest,
        batch: Sequence[Segment],
        timeout_s: float,
        *,
        labels: Sequence[Verdict] = (),
    ) -> SpokenReply | str:
        """The model's answer for `batch`, or the fixed word for why there is none."""
        try:
            call = asyncio.ensure_future(
                self._client.structured(self.structured_request(request, batch, timeout_s, labels))
            )
            self._running.add(call)
            call.add_done_callback(self._finished)
            result = await asyncio.wait_for(asyncio.shield(call), timeout_s)
        except TimeoutError:
            call.add_done_callback(lambda late: self._late(request, batch, late))
            return "deadline"
        except Exception as error:  # no key, or a bug in an adapter: the source text is sent
            return type(error).__name__
        if isinstance(result, ModelFailure):
            return result.kind.value
        return result.value

    def take(
        self, request: SpeakRequest, batch: Sequence[Segment], answer: SpokenReply
    ) -> dict[str, str]:
        """The texts of `answer` that pass the gate, remembered for the next request. A
        label or description that is worth asking again is neither returned nor remembered,
        but for a label handed back as written on a phone call, which has no further call
        (`Round._give_up`)."""
        kept: dict[str, str] = {}
        verdicts = judged(
            batch, answer, request.language, roman=self._roman(request), kept=self._kept(request)
        )
        for verdict in verdicts:
            said_as_written = request.spoken and verdict.reason == "echo"
            if verdict.text is not None and (not verdict.again or said_as_written):
                kept[verdict.segment.id] = verdict.text
                self._remember(request, verdict.segment, verdict.text)
            else:
                _fallback(verdict.reason or "refused", request.language, verdict.segment.kind)
        return kept

    def take_late(
        self, request: SpeakRequest, batch: Sequence[Segment], result: ModelResult[SpokenReply]
    ) -> None:
        """What a call returned after its deadline: nobody is waiting for it, but the texts
        that pass the gate are remembered for the next request."""
        if isinstance(result, ModelFailure):
            _fallback(result.kind.value, request.language)
            return
        self.take(request, batch, result.value)

    def _late(
        self,
        request: SpeakRequest,
        batch: Sequence[Segment],
        call: "asyncio.Future[ModelResult[SpokenReply]]",
    ) -> None:
        if call.cancelled() or call.exception() is not None:
            return
        try:
            self.take_late(request, batch, call.result())
        except Exception as error:  # a done callback must not raise
            _fallback(type(error).__name__, request.language)

    def _finished(self, call: "asyncio.Future[ModelResult[SpokenReply]]") -> None:
        self._running.discard(call)
        if not call.cancelled():
            call.exception()  # read it, so a late failure is not reported as never retrieved

    def _kept(self, request: SpeakRequest) -> frozenset[str]:
        return self._profile.kept_words(spoken=request.spoken, roman=self._roman(request))

    def structured_request(
        self,
        request: SpeakRequest,
        batch: Sequence[Segment],
        timeout_s: float,
        labels: Sequence[Verdict] = (),
    ) -> StructuredRequest[SpokenReply]:
        """One call. With `labels` it is the call that asks for option labels and
        descriptions again: each segment then says what was wrong with the first answer,
        and the prompt ref ends in `+labels`."""
        style = self._profile.style.lines(spoken=request.spoken, roman=self._roman(request))
        first = {verdict.segment.id: verdict for verdict in labels}
        segments: list[dict[str, object]] = []
        for segment in batch:
            item: dict[str, object] = {
                "id": segment.id,
                "kind": segment.kind,
                "max_chars": segment.max_chars,
                "text": segment.text,
            }
            verdict = first.get(segment.id)
            if verdict is not None and verdict.reason == "length" and verdict.text is not None:
                item["problem"] = "too_long"
                item["rejected_answer"] = verdict.text
                item["rejected_answer_chars"] = len(verdict.text)
            elif verdict is not None:
                item["problem"] = "not_translated"
            segments.append(item)
        payload = {"language": request.language, "segments": segments}
        ref = self._profile.prompt_ref
        return StructuredRequest(
            tier=Tier.SPEAKING,
            output_schema=SpokenReply,
            instructions=speaking_instructions(
                language=request.language,
                spoken=request.spoken,
                keep_latin=self._profile.kept(spoken=request.spoken, roman=self._roman(request)),
                style=style,
                roman=self._roman(request),
                label_retry=bool(labels),
            ),
            context=[TextPart(json.dumps(payload, ensure_ascii=False))],
            scope=ModelCallScope(
                tenant_id=self._tenant_id,
                purpose=ModelPurpose.TRANSLATION,
                prompt_ref=f"{ref}+{LABEL_RETRY_REF}" if labels else ref,
                conversation_id=request.conversation_id,
                turn_id=request.turn_id,
            ),
            system_prompt=ENGINE_SYSTEM_PROMPT,
            timeout_s=timeout_s,
        )

    def _stays(self, request: SpeakRequest, segment: Segment) -> bool:
        """A chat label that is only codes, dates and numbers ("Jan 2026", an account number,
        an amount, an abbreviation) is not sent to the model: it stays as written, so no
        answer can spoil it. A label of listed words alone is still sent (the language may
        add its own verb to it), and on a phone call every label is said, as a voice reads
        it."""
        text = " ".join(segment.text.split())
        return (
            segment.kind == "label"
            and not request.spoken
            and bool(text)
            and (segment.max_chars is None or len(text) <= segment.max_chars)
            and not translatable(text)
        )

    @staticmethod
    def _roman(request: SpeakRequest) -> bool:
        """Latin letters only for a chat reply in Bengali or Hindi."""
        return request.roman and not request.spoken and request.language != "en"

    def _key(self, request: SpeakRequest, segment: Segment) -> tuple[str, ...]:
        return (
            self._profile.prompt_ref,
            request.language,
            "roman" if self._roman(request) else "native",
            "voice" if request.spoken else "chat",
            segment.kind,
            str(segment.max_chars),
            hashlib.sha256(segment.text.encode("utf-8")).hexdigest(),
        )

    def _remembered(self, request: SpeakRequest, segment: Segment) -> str | None:
        key = self._key(request, segment)
        text = self._memo.get(key)
        if text is not None:
            self._memo.move_to_end(key)
        return text

    def _remember(self, request: SpeakRequest, segment: Segment, text: str) -> None:
        self._memo[self._key(request, segment)] = text
        while len(self._memo) > self._memo_size:
            self._memo.popitem(last=False)
