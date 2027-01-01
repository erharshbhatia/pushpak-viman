"""Deterministic reading of customer answers: yes/no and option selection.

Only unambiguous answers are accepted; anything else is asked again. The conversation layer resolves
free text it can interpret into a button payload before delivering the turn.
"""

import re
from collections.abc import Sequence

from engine.domain.outcome import ChoiceOption
from engine.domain.turn import Turn

YES = "yes"
NO = "no"
_YES_WORDS = frozenset(
    {"yes", "y", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "correct", "right"}
    | {"haan", "han", "ha"}
)
_NO_WORDS = frozenset({"no", "n", "nope", "nah", "not", "cancel", "stop", "nahi", "na"})
_POLITE_WORDS = frozenset({"please", "pls", "thanks", "thank", "you", "ji", "sir", "madam"})
_WORD = re.compile(r"[a-z]+")
_JOINED = re.compile(r"[-/]|(?<=[^\W\d_])\.(?=[^\W\d_])")


def read_yes_no(turn: Turn) -> str | None:
    """`yes`, `no`, or None when the answer is not clearly one of them."""
    if turn.button in (YES, NO):
        return turn.button
    return read_yes_no_text(turn.text or "")


def read_yes_no_text(text: str) -> str | None:
    words = set(_WORD.findall(text.lower()))
    said_yes = bool(words & _YES_WORDS)
    said_no = bool(words & _NO_WORDS)
    if said_yes == said_no:
        return None
    return YES if said_yes else NO


def only_yes_or_no(text: str) -> bool:
    """The text says yes or no and nothing else: with those words taken out, no letter or
    digit is left."""
    rest = _WORD.sub(
        lambda m: "" if m.group() in _YES_WORDS | _NO_WORDS else m.group(), text.lower()
    )
    return read_yes_no_text(text) is not None and not any(c.isalnum() for c in rest)


def yes_or_no_in_plain_words(text: str) -> bool:
    """The text is plain words only (letters, with sentence punctuation) and one of them is
    a yes or a no word: "yes please", "no thanks"."""
    parts = _plain_parts(text)
    return parts is not None and any(part in _YES_WORDS | _NO_WORDS for part in parts)


def yes_or_no_beside_other_words(text: str) -> bool:
    """Plain words that hold a yes or a no word and also a word that is neither one nor a
    polite word: "Y Ramesh", "Han Li", "Na Li". Such a reply may be a value (a name) as well
    as a yes or a no, so neither is taken from it."""
    parts = _plain_parts(text)
    if parts is None or not any(part in _YES_WORDS | _NO_WORDS for part in parts):
        return False
    return any(part not in _YES_WORDS | _NO_WORDS | _POLITE_WORDS for part in parts)


def _plain_parts(text: str) -> list[str] | None:
    """The words of a text made of letters and sentence punctuation only, else None. A
    hyphen, a slash and a dot between letters part words as a space does ("no-thanks")."""
    spaced = _JOINED.sub(" ", text.lower())
    parts = [part.strip(".,!?") for part in spaced.split()]
    parts = [part for part in parts if part]
    return parts if all(part.isalpha() for part in parts) else None


def read_choice(turn: Turn, options: Sequence[ChoiceOption]) -> str | None:
    """The id of the chosen option: a button payload, the id or label typed exactly
    (case-insensitive), or the option's 1-based number. None if unclear."""
    ids = [option.id for option in options]
    if turn.button is not None:
        return turn.button if turn.button in ids else None
    text = (turn.text or "").strip().lower()
    if not text:
        return None
    for option in options:
        if text in (option.id.lower(), option.label.strip().lower()):
            return option.id
    if text.isdigit() and 1 <= int(text) <= len(options):
        return options[int(text) - 1].id
    return None
