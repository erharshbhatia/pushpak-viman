"""Whether any part of a message could be the value a slot's declared pattern asks for.

The rules use this before delivering a whole-message free value to a workflow question whose
slot declares a `pattern`: a message nothing of which could satisfy the pattern is not an
answer, so delivering it would only use up one of the workflow's attempts. The check reads
only what the workflow itself declares (the pattern) and knows nothing of what the slot is.
It is deliberately generous: anything that might be the value counts, so the workflow's own
extractor and validation still judge every plausible answer (a wrong value included).
`reads_as_words` narrows the rule to language: a message with no plain word in it (digits,
a code, an address of the wrong form) is an attempt at the value and is always delivered.
"""

import re
import unicodedata
from functools import lru_cache

import structlog

log = structlog.get_logger(__name__)

MAX_TESTED_CHARS = 500
"""Only the first characters of a message are tested (one chat message; the pattern comes
from a published graph, a trusted author): this bounds the work a pattern can cause."""
MAX_SPAN_WORDS = 12
"""The most whitespace-separated words one candidate span joins (a value written in parts)."""


def could_fit(pattern: str, message: str) -> bool:
    """True unless no part of `message` could satisfy `pattern`.

    The exact definition: the message (its first `MAX_TESTED_CHARS` characters) is split on
    whitespace into words. A candidate is any run of 1 to `MAX_SPAN_WORDS` consecutive words,
    plus the whole message, each taken twice: as written (the words joined by one space) and
    compacted (every character that is not a letter or a digit removed, so "123 456-789" and
    "(123456789)." give "123456789"). The message could fit when `re.search(pattern, c)`
    finds a match in at least one candidate `c`, with the pattern exactly as declared (no
    flags). Search semantics let an unanchored pattern match anywhere in a candidate; an
    anchored one (`^...$`) is tested against every span on its own, so a value embedded in a
    sentence, spaced or hyphenated, still counts.

    A pattern that does not compile is never a reason to hold a message back: it returns
    True (and is logged once per pattern)."""
    compiled = _compiled(pattern)
    if compiled is None:
        return True
    words = message[:MAX_TESTED_CHARS].split()
    if not words:
        return False
    candidates = {" ".join(words)}
    for start in range(len(words)):
        for end in range(start + 1, min(start + MAX_SPAN_WORDS, len(words)) + 1):
            candidates.add(" ".join(words[start:end]))
    return any(
        compiled.search(text) is not None or compiled.search(_compact(text)) is not None
        for text in candidates
    )


def reads_as_words(message: str) -> bool:
    """True when at least one whitespace-separated part of `message` is a plain word.

    A plain word is made of letters only (combining marks and apostrophes included), once
    the punctuation around it is set aside: "why", "supply?", "don't", a word of any script.
    A part with a digit or a symbol inside it ("12345", "2025-2026", "a..b@x.test") is not
    one. A message with no plain word is an attempt at a value, however wrong its form, and
    the workflow's own validation is the one to answer it; a message with one is language.
    An empty message has no plain word."""
    return any(_plain_word(part) for part in message[:MAX_TESTED_CHARS].split())


def _plain_word(part: str) -> bool:
    core = part.strip("".join(ch for ch in set(part) if not (_letter(ch) or ch.isalnum())))
    return bool(core) and all(_letter(ch) or ch in "'\u2019" for ch in core)


def _letter(ch: str) -> bool:
    return unicodedata.category(ch)[0] in "LM"


def _compact(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum())


@lru_cache(maxsize=256)
def _compiled(pattern: str) -> re.Pattern[str] | None:
    """Cached, so an invalid pattern is logged once (per process, while it stays cached)."""
    try:
        return re.compile(pattern)
    except re.error as error:
        log.warning("answer_fit.invalid_pattern", pattern=pattern, error=str(error))
        return None
