"""Type compatibility from declared types alone (`graph/type_fit.py`): only clear
mismatches are False; what cannot be told from the types is None."""

import pytest

from engine.expr.port import OperandKind
from engine.graph.type_fit import describe, literal_fits, type_fits
from engine.graph.typecheck import resolve_path
from engine.graph.types import InMemoryTypeRegistry, TypeDef, TypeParseError, TypeRef, parse_type


def _t(text: str) -> TypeRef:
    parsed = parse_type(text)
    assert not isinstance(parsed, TypeParseError)
    return parsed


@pytest.mark.parametrize(
    ("actual", "expected", "fits"),
    [
        ("string", "string", True),
        ("string", "vendor.Account", False),
        ("vendor.Account", "vendor.Account", True),
        ("local.Copy", "vendor.Account", None),
        ("map<string, int>", "vendor.Account", None),
        ("list<vendor.Account>", "vendor.Account", False),
        ("list<int>", "list<decimal>", True),
        ("list<string>", "list<int>", False),
        ("enum[A, B]", "enum[A, B, C]", True),
        ("enum[A, D]", "enum[A, B, C]", False),
        ("string", "enum[A, B]", None),
        ("int", "enum[A, B]", False),
        ("enum[A]", "string", True),
        ("date", "string", True),
        ("int", "string", False),
        ("int", "decimal", True),
        ("decimal", "int", None),
        ("string", "int", False),
        ("int", "duration", True),
        ("string", "date", None),
        ("bool", "string", False),
        ("string", "bool", False),
    ],
)
def test_type_fits(actual: str, expected: str, fits: bool | None) -> None:
    assert type_fits(_t(actual), _t(expected)) is fits


@pytest.mark.parametrize(
    ("kind", "text", "expected", "fits"),
    [
        (OperandKind.STRING, "PAID", "enum[PENDING, PAID]", True),
        (OperandKind.STRING, "PAYED", "enum[PENDING, PAID]", False),
        (OperandKind.STRING, None, "enum[PENDING, PAID]", None),
        (OperandKind.STRING, "x", "string", True),
        (OperandKind.STRING, "2026-10-03", "date", True),
        (OperandKind.STRING, "one", "list<string>", False),
        (OperandKind.STRING, "1", "int", False),
        (OperandKind.NUMBER, None, "decimal", True),
        (OperandKind.NUMBER, None, "duration", True),
        (OperandKind.NUMBER, None, "string", False),
        (OperandKind.BOOL, None, "bool", True),
        (OperandKind.BOOL, None, "enum[A]", False),
        (OperandKind.MAP, None, "vendor.Account", True),
        (OperandKind.LIST, None, "vendor.Account", False),
        (OperandKind.NULL, None, "string", None),
        (OperandKind.OTHER, None, "string", None),
    ],
)
def test_literal_fits(
    kind: OperandKind, text: str | None, expected: str, fits: bool | None
) -> None:
    assert literal_fits(kind, text, _t(expected)) is fits


def test_resolve_path_walks_records_lists_and_maps() -> None:
    types = InMemoryTypeRegistry(
        [
            TypeDef.of("x.Invoice", {"lines": "list<x.Line>"}),
            TypeDef.of("x.Line", {"amount": "decimal"}),
        ]
    )

    assert resolve_path(_t("x.Invoice"), ("lines", 0, "amount"), types) == _t("decimal")
    assert resolve_path(_t("map<string, int>"), ("any",), types) == _t("int")
    assert resolve_path(_t("x.Invoice"), ("missing",), types) is None
    assert resolve_path(_t("x.Invoice"), ("lines", "amount"), types) is None
    assert resolve_path(_t("x.Unknown"), ("a",), types) is None


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("enum[A, B]", "one of A, B"),
        ("list<vendor.Invoice>", "a list of vendor.Invoice"),
        ("string", "text"),
        ("int", "an int"),
        ("bool", "true/false (bool)"),
        ("vendor.Account", "one vendor.Account"),
    ],
)
def test_types_are_described_in_words(text: str, words: str) -> None:
    assert describe(_t(text)) == words
