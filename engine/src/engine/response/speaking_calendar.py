"""Month names and parts of the day in a spoken reply, for the speaking gate.

A count of digits cannot tell that "27 Jan" became "27 February" or that "5 pm" became
"5 in the morning": the digits are the same. These two readers name the months and the
am/pm halves a text mentions, in English, Bengali and Hindi, so `engine.response.speaking`
can compare the source text with the model's wording.

Both are deliberately strict towards refusal: a word that merely looks like a month makes the
texts differ, and the source text is sent. The one exception is a capital "May" with no number
beside it, which English cannot tell from the verb: it may stand for the month or not
(`same_months`). The word lists are language knowledge, not tenant wording.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

_NUKTAS = str.maketrans("", "", "়़")


def _plain(text: str) -> str:
    """NFC without nuktas, so `য়` typed as one character or as two reads the same, and
    `फ़रवरी` is `फरवरी`."""
    return unicodedata.normalize("NFC", text).translate(_NUKTAS)


# --- months ----------------------------------------------------------------------------------

_ENGLISH = (
    "jan(?:uary)?",
    "feb(?:ruary)?",
    "mar(?:ch)?",
    "apr(?:il)?",
    "may",
    "june?",
    "july?",
    "aug(?:ust)?",
    "sep(?:t(?:ember)?)?",
    "oct(?:ober)?",
    "nov(?:ember)?",
    "dec(?:ember)?",
)
_MAY = 5
# A month is written with a capital first letter ("you may pay" is not a month).
_ENGLISH_MONTH = re.compile(
    r"(?<![A-Za-z])(?:"
    + "|".join(
        f"(?P<m{number}>{name[0].upper()}(?i:{name[1:]}))"
        for number, name in enumerate(_ENGLISH, start=1)
    )
    + r")(?![A-Za-z])"
)
# "May" is also a common first word ("May I help you?"): it is a month only next to a number.
_DAY_BEFORE = re.compile(r"(?<![\d.,])\d{1,2}(?:st|nd|rd|th)?[\s-]+$")
_NUMBER_AFTER = re.compile(r"\.?,?[\s-]+\d")

_BN = r"ঀ-৿"
_HI = r"ऀ-ॣ॰-ॿ"
# After a Bengali word: its end, or the endings "-e" / "-er" ("মার্চে", "মার্চের"), so that
# "মার্চেন্ট" (merchant) and "জুনিয়র" (junior) are not months.
_BN_WORD_END = rf"(?:(?![{_BN}])|ের?(?![{_BN}]))"

_BENGALI: tuple[tuple[str, bool], ...] = (
    # (names separated by "|", whether any ending may follow)
    ("জানুয়ার|জানুআর", True),
    ("ফেব্রুয়ার|ফেব্রুআর", True),
    ("মার্চ", False),
    ("এপ্রিল", True),
    ("মে", False),
    ("জুন", False),
    ("জুলাই", True),
    ("আগস্ট|অগাস্ট|অগস্ট|আগষ্ট", True),
    ("সেপ্টেম্ব", True),
    ("অক্টোব", True),
    ("নভেম্ব", True),
    ("ডিসেম্ব", True),
)
_HINDI: tuple[str, ...] = (
    "जनवरी",
    "फ़रवरी",
    "मार्च",
    "अप्रैल",
    "मई",
    "जून",
    "जुलाई",
    "अगस्त",
    "सितंबर|सितम्बर",
    "अक्टूबर|अक्तूबर",
    "नवंबर|नवम्बर",
    "दिसंबर|दिसम्बर",
)


def _bengali(names: str, any_ending: bool) -> str:
    return rf"(?<![{_BN}])(?:{_plain(names)}){'' if any_ending else _BN_WORD_END}"


def _hindi(names: str) -> str:
    return rf"(?<![{_HI}])(?:{_plain(names)})(?![{_HI}])"


_NATIVE_MONTH = re.compile(
    "|".join(
        f"(?P<m{number}>{_bengali(*bengali)}|{_hindi(hindi)})"
        for number, (bengali, hindi) in enumerate(zip(_BENGALI, _HINDI, strict=True), start=1)
    )
)


def _month(match: re.Match[str]) -> int:
    return int(match.lastgroup[1:]) if match.lastgroup else 0


def _next_to_a_number(text: str, match: re.Match[str]) -> bool:
    return bool(
        _DAY_BEFORE.search(text, 0, match.start()) or _NUMBER_AFTER.match(text, match.end())
    )


def months(text: str) -> Counter[int]:
    """The months `text` names for certain (1-12), each as often as it is named: English
    names and abbreviations with a capital first letter, and the Bengali and Hindi names. A
    month written as a number ("27/01/2026") is a number, not a name. A capital "May" with no
    number beside it is not counted here (`unsure_mays`)."""
    found: Counter[int] = Counter()
    for match in _ENGLISH_MONTH.finditer(text):
        number = _month(match)
        if number == _MAY and not _next_to_a_number(text, match):
            continue
        found[number] += 1
    for match in _NATIVE_MONTH.finditer(_plain(text)):
        found[_month(match)] += 1
    return found


def unsure_mays(text: str) -> int:
    """How often `text` has a capital "May" with no number beside it: the month ("Your
    statement for May is ready", an option named "May") or the verb at the start of a
    sentence ("May I help you?"). Letters cannot tell which."""
    return sum(
        1
        for match in _ENGLISH_MONTH.finditer(text)
        if _month(match) == _MAY and not _next_to_a_number(text, match)
    )


def same_months(source: str, text: str) -> bool:
    """Whether `text` names the months `source` names, each as often. Every month but May
    must match exactly. For May, each "May" that may or may not be the month (`unsure_mays`)
    is allowed to count or not, on either side: "for May" said as "मई का" is the same month,
    and "May I help you?" needs no month in the answer."""
    asked, said = months(source), months(text)
    if any(asked[number] != said[number] for number in range(1, 13) if number != _MAY):
        return False
    return asked[_MAY] <= said[_MAY] + unsure_mays(text) and said[_MAY] <= asked[
        _MAY
    ] + unsure_mays(source)


_ONE_MONTH = re.compile(r"[A-Za-z]+")


def is_month_name(word: str) -> bool:
    """Whether `word` alone is an English month name or abbreviation, in any case."""
    return bool(_ONE_MONTH.fullmatch(word)) and (
        _ENGLISH_MONTH.fullmatch(word.capitalize()) is not None
    )


# --- am and pm -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DayHalves:
    """How often a text says a time is before noon, after noon, or at night (which a
    language may say for both: "রাত 2টা" is 2 am, "রাত 9টা" is 9 pm)."""

    am: int = 0
    pm: int = 0
    night: int = 0


_CLOCK = re.compile(r"(?<![\d.])\d{1,2}(?:[:.]\d{2})?\s*([ap])\.?\s?m(?![a-z])", re.IGNORECASE)


def _words(bengali: str, hindi: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![{_BN}])(?:{_plain(bengali)})|{_hindi(hindi)}")


_AM = _words("সকাল|ভোর|পূর্বাহ্ন|পূর্বাহ্ণ|এএম|এ\\.এম", "सुबह|सवेरे|सुबेरे|प्रातः|प्रात|पूर्वाह्न|एएम")
_PM = _words(
    "দুপুর|বিকেল|বিকাল|সন্ধ্যা|সন্ধে|অপরাহ্ন|অপরাহ্ণ|পিএম|পি\\.এম",
    "दोपहर|शाम|सायं|सायंकाल|अपराह्न|पीएम",
)
_NIGHT = _words("রাত", "रात|रात्रि")


def clock_halves(text: str) -> DayHalves:
    """The am/pm marks written after a clock time in Latin letters ("5 pm", "10:30 a.m.")."""
    marks = Counter(match.group(1).lower() for match in _CLOCK.finditer(text))
    return DayHalves(am=marks["a"], pm=marks["p"])


def day_halves(text: str) -> DayHalves:
    """Every way `text` says which half of the day a time is in: am/pm after a clock time,
    and the Bengali and Hindi words for morning, afternoon, evening and night."""
    clock = clock_halves(text)
    plain = _plain(text)
    return DayHalves(
        am=clock.am + len(_AM.findall(plain)),
        pm=clock.pm + len(_PM.findall(plain)),
        night=len(_NIGHT.findall(plain)),
    )


def same_day_halves(source: str, text: str) -> bool:
    """Whether `text` keeps the am/pm of the clock times in `source`. Checked only when the
    source has such a time: each am needs a morning (or night) word, each pm an afternoon,
    evening (or night) word, and a half the source never names must not appear."""
    asked = clock_halves(source)
    if not asked.am and not asked.pm:
        return True
    said = day_halves(text)
    if (said.am and not asked.am) or (said.pm and not asked.pm):
        return False
    return said.am + said.night >= asked.am and said.pm + said.night >= asked.pm
