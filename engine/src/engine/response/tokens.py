"""Consequential tokens in text: dates, months, times, numbers/amounts, and identifiers.

The validator extracts these from model-phrased text and from the evidence, in the
same canonical form, so `₹1,23,456.00`, `123456`, and `Decimal("123456.0")` are one number,
and `27 Sep 2026`, `27/09/2026`, and `2026-09-27` are one date. Canonicalization is
deliberately small and symmetric: anything it cannot place is compared as an exact token.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from enum import StrEnum

from engine.expr.unknown import Value


class TokenKind(StrEnum):
    DATE = "DATE"
    MONTH = "MONTH"
    TIME = "TIME"
    NUMBER = "NUMBER"
    ID = "ID"


@dataclass(frozen=True, slots=True)
class Token:
    kind: TokenKind
    canonical: str
    text: str


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = (
    r"(?P<{name}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_ORD = r"(?:st|nd|rd|th)?"
_PATTERNS: tuple[tuple[str, str], ...] = (
    ("iso", r"(?P<iso_y>\d{4})-(?P<iso_m>\d{1,2})-(?P<iso_d>\d{1,2})(?:[T ][\d:.+Z-]+)?"),
    ("dmy", r"(?P<dmy_d>\d{1,2})[/.-](?P<dmy_m>\d{1,2})[/.-](?P<dmy_y>\d{4})"),
    ("dmony", rf"(?P<dm_d>\d{{1,2}}){_ORD}\s+{_MONTH.format(name='dm_m')},?\s+(?P<dm_y>\d{{4}})"),
    ("monyd", rf"{_MONTH.format(name='md_m')}\s+(?P<md_d>\d{{1,2}}){_ORD},?\s+(?P<md_y>\d{{4}})"),
    ("mony", rf"{_MONTH.format(name='my_m')},?\s+(?P<my_y>\d{{4}})"),
    ("time", r"(?P<t_h>\d{1,2}):(?P<t_m>\d{2})(?:\s*(?P<t_ap>[ap])\.?m\.?)?"),
    ("hour", r"(?P<h_h>\d{1,2})\s*(?P<h_ap>[ap])\.?m\.?"),
    ("ordinal", r"(?P<ord>\d+)(?:st|nd|rd|th)"),
    ("id", r"(?=[a-z0-9-]*\d)(?=[a-z0-9-]*[a-z])[a-z0-9][a-z0-9-]{3,}"),
    ("number", r"(?:₹|rs\.?|inr)?\s*(?P<num>\d[\d,]*(?:\.\d+)?)"),
)
_TOKEN = re.compile(
    "|".join(rf"(?<![\w]){pattern}(?![\w])" for _, pattern in _PATTERNS), re.IGNORECASE
)


def tokens_in(text: str) -> Iterator[Token]:
    """Every consequential token in `text`, left to right."""
    for match in _TOKEN.finditer(text):
        token = _classify(match)
        if token is not None:
            yield token


def canonical_values(values: Iterable[Value]) -> frozenset[tuple[TokenKind, str]]:
    """The canonical tokens evidence values support (typed values and tokens in text)."""
    found: set[tuple[TokenKind, str]] = set()
    for value in values:
        found.update(_value_tokens(value))
    return frozenset(found)


def _value_tokens(value: Value) -> Iterator[tuple[TokenKind, str]]:
    if value is None or isinstance(value, bool | dict | list):
        return
    if isinstance(value, int | float | Decimal):
        number = _number(str(value))
        if number is not None:
            yield TokenKind.NUMBER, number
    elif isinstance(value, datetime):
        yield from _date_tokens(value.date())
        yield TokenKind.TIME, f"{value.hour:02d}:{value.minute:02d}"
    elif isinstance(value, timedelta):
        seconds = int(value.total_seconds())
        for unit in (1, 60, 3600, 86400):
            if seconds % unit == 0:
                yield TokenKind.NUMBER, str(seconds // unit)
    else:
        for token in tokens_in(value):
            yield token.kind, token.canonical
        text = value.strip().upper()
        if text:
            yield TokenKind.ID, text


def _date_tokens(day: date) -> Iterator[tuple[TokenKind, str]]:
    yield TokenKind.DATE, day.isoformat()
    yield TokenKind.MONTH, f"{day.year:04d}-{day.month:02d}"
    yield TokenKind.NUMBER, str(day.year)


def _classify(match: re.Match[str]) -> Token | None:
    groups = {key: value for key, value in match.groupdict().items() if value is not None}
    text = match.group(0).strip()
    if "iso_y" in groups:
        return _date(text, groups["iso_y"], groups["iso_m"], groups["iso_d"])
    if "dmy_y" in groups:
        return _date(text, groups["dmy_y"], groups["dmy_m"], groups["dmy_d"])
    if "dm_y" in groups:
        return _date(text, groups["dm_y"], _month_number(groups["dm_m"]), groups["dm_d"])
    if "md_y" in groups:
        return _date(text, groups["md_y"], _month_number(groups["md_m"]), groups["md_d"])
    if "my_y" in groups:
        month = f"{int(groups['my_y']):04d}-{int(_month_number(groups['my_m'])):02d}"
        return Token(TokenKind.MONTH, month, text)
    if "t_h" in groups:
        return _time(text, groups["t_h"], groups["t_m"], groups.get("t_ap"))
    if "h_h" in groups:
        return _time(text, groups["h_h"], "00", groups["h_ap"])
    if "ord" in groups:
        return Token(TokenKind.NUMBER, str(int(groups["ord"])), text)
    if "num" in groups:
        number = _number(groups["num"])
        return None if number is None else Token(TokenKind.NUMBER, number, text)
    return Token(TokenKind.ID, text.upper(), text)


def _date(text: str, year: str, month: str, day: str) -> Token:
    try:
        return Token(TokenKind.DATE, date(int(year), int(month), int(day)).isoformat(), text)
    except ValueError:
        return Token(TokenKind.ID, text.upper(), text)


def _time(text: str, hour: str, minute: str, meridiem: str | None) -> Token:
    hours = int(hour) % 12 if meridiem else int(hour)
    if meridiem and meridiem.lower() == "p":
        hours += 12
    return Token(TokenKind.TIME, f"{hours:02d}:{int(minute):02d}", text)


def _month_number(name: str) -> str:
    return str(_MONTHS.index(name.lower()[:3]) + 1)


def _number(raw: str) -> str | None:
    """`1,23,456.00` → `123456`; `0.50` → `0.5`."""
    try:
        number = Decimal(raw.replace(",", "").rstrip("."))
    except InvalidOperation:
        return None
    if not number.is_finite():
        return None
    normalized = number.normalize()
    return f"{normalized:f}" if normalized != normalized.to_integral() else str(int(normalized))
