"""Canonical tokens shared by the validator's text and evidence sides."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from engine.response.tokens import TokenKind, canonical_values, tokens_in


@pytest.mark.parametrize(
    ("text", "kind", "canonical"),
    [
        ("₹1,23,456.00", TokenKind.NUMBER, "123456"),
        ("Rs. 99.50", TokenKind.NUMBER, "99.5"),
        ("10000006", TokenKind.NUMBER, "10000006"),
        ("27 Sep 2026", TokenKind.DATE, "2026-09-27"),
        ("27th September, 2026", TokenKind.DATE, "2026-09-27"),
        ("Sep 27, 2026", TokenKind.DATE, "2026-09-27"),
        ("27/09/2026", TokenKind.DATE, "2026-09-27"),
        ("2026-09-27T10:00:00+05:30", TokenKind.DATE, "2026-09-27"),
        ("August 2026", TokenKind.MONTH, "2026-08"),
        ("9:30 pm", TokenKind.TIME, "21:30"),
        ("5pm", TokenKind.TIME, "17:00"),
        ("3rd", TokenKind.NUMBER, "3"),
        ("dkt-2026-001", TokenKind.ID, "DKT-2026-001"),
    ],
)
def test_tokens_are_canonical(text: str, kind: TokenKind, canonical: str) -> None:
    tokens = list(tokens_in(f"see {text}."))
    assert [(t.kind, t.canonical) for t in tokens] == [(kind, canonical)]


def test_plain_words_have_no_tokens() -> None:
    assert list(tokens_in("We decided to march on; may the season be mild.")) == []


def test_evidence_values_yield_typed_and_textual_tokens() -> None:
    found = canonical_values(
        [
            Decimal("1500.00"),
            datetime(2026, 10, 5, 18, 0, tzinfo=UTC),
            "Receipt RC-1 on 2026-09-01",
            True,
            None,
        ]
    )
    assert (TokenKind.NUMBER, "1500") in found
    assert (TokenKind.DATE, "2026-10-05") in found
    assert (TokenKind.MONTH, "2026-10") in found
    assert (TokenKind.TIME, "18:00") in found
    assert (TokenKind.DATE, "2026-09-01") in found
