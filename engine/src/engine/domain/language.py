"""Supported customer reply languages, separate from the engine's source-text locale."""

import re
from typing import Literal

type ReplyLanguage = Literal["en", "hi", "bn"]

LANGUAGE_LABELS: dict[ReplyLanguage, str] = {"bn": "Bengali", "hi": "Hindi", "en": "English"}
_SUPPORTED: dict[str, ReplyLanguage] = {"en": "en", "hi": "hi", "bn": "bn"}
_LANGUAGE_TAG = re.compile(r"([a-z]{2,3})(?:[-_][a-z0-9]{1,8})*")


def supported_language(value: str) -> ReplyLanguage | None:
    """A supported bare language code from a locale tag, or None for unsupported input."""
    return _SUPPORTED.get(language_code(value) or "")


def language_code(value: str) -> str | None:
    match = _LANGUAGE_TAG.fullmatch(value.strip().lower())
    return match.group(1) if match is not None else None


_FOLDED_DIGITS = str.maketrans(
    {
        **{chr(0x09E6 + digit): str(digit) for digit in range(10)},  # Bengali digits
        **{chr(0x0966 + digit): str(digit) for digit in range(10)},  # Devanagari digits
    }
)


_BENGALI = re.compile("[\u0980-\u09ff]")
_DEVANAGARI = re.compile("[\u0900-\u0963\u0966-\u097f]")
"""Without the danda and double danda, which Bengali is written with too."""


def script_language(text: str) -> ReplyLanguage | None:
    """The supported language whose own letters `text` is written in, the more frequent one
    when it holds both; None for Latin letters, which every supported language is typed in."""
    bengali, hindi = len(_BENGALI.findall(text)), len(_DEVANAGARI.findall(text))
    if not bengali and not hindi:
        return None
    return "bn" if bengali >= hindi else "hi"


def fold_digits(text: str) -> str:
    """`text` with Bengali and Devanagari digits written as 0-9, so a number reads the same
    to patterns, validators and connectors whatever script the customer typed it in."""
    return text.translate(_FOLDED_DIGITS)
