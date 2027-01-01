"""Checking the model's evidence against the message.

The reading quotes words of the customer's message (an answer's `quote`, a free value, a
request's details). These functions check that the quoted words are really in the message,
as a run of whole words (case and punctuation around words ignored). They read no meaning
from the words: what the words mean is the model's proposal; whether they were said is not.
"""

import unicodedata


def words(text: str) -> list[str]:
    """The text's words, in any script: one Unicode form (NFKC), case folded, with no
    invisible format characters (zero-width joiners in Bengali or Devanagari text) and no
    punctuation or symbols at either end, so a quote copied in another encoding of the same
    letters is still the same words."""
    plain = "".join(c for c in unicodedata.normalize("NFKC", text) if not _invisible(c))
    stripped = (_strip_marks(w) for w in plain.casefold().split())
    return [w for w in stripped if w]


def _invisible(char: str) -> bool:
    return unicodedata.category(char) == "Cf"


def said_in(quote: str, text: str | None) -> bool:
    """`quote` is a run of whole words of `text`."""
    if text is None:
        return False
    return _run_at(words(quote), words(text))


def part_of(quote: str | None, text: str | None) -> bool:
    """`quote` is a run of whole words of `text`, shorter than all of it."""
    if not quote or text is None:
        return False
    said, every = words(quote), words(text)
    return len(said) < len(every) and _run_at(said, every)


def _run_at(said: list[str], every: list[str]) -> bool:
    if not said:
        return False
    return any(every[i : i + len(said)] == said for i in range(len(every) - len(said) + 1))


def _strip_marks(word: str) -> str:
    """The word without punctuation or symbols at either end."""
    start, end = 0, len(word)
    while start < end and unicodedata.category(word[start])[0] in "PS":
        start += 1
    while end > start and unicodedata.category(word[end - 1])[0] in "PS":
        end -= 1
    return word[start:end]
