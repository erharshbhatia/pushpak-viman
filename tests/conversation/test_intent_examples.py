"""The shipped workflows' intent examples stay clear of each other: the reading model tells two
requests apart by their examples, so no example may serve (or nearly serve) two intents. Checks a
property of `graphs/`, whatever its wording."""

import re
from itertools import combinations
from pathlib import Path
from typing import Any, cast

import pytest

from engine.graph.loader import load_graph_dir

GRAPHS = Path(__file__).parents[2] / "graphs"
JACCARD_LIMIT = 0.6

type Examples = dict[str, set[str]]


def _normalize(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold()).split())


def _jaccard(a: str, b: str) -> float:
    left, right = set(a.split()), set(b.split())
    return len(left & right) / len(left | right) if left | right else 0.0


def _shipped() -> dict[str, Examples]:
    """Every intent's normalized examples, per language."""
    found: dict[str, Examples] = {}
    for directory in sorted(p.parent for p in GRAPHS.glob("*/graph.yaml")):
        loaded = load_graph_dir(directory)
        assert not isinstance(loaded, list), loaded
        for intent in cast(list[dict[str, Any]], loaded.data.get("intents") or []):
            assert intent["id"] not in found, f"{intent['id']} is served by two graphs"
            found[intent["id"]] = {
                lang: {_normalize(text) for text in texts}
                for lang, texts in (intent.get("examples") or {}).items()
            }
    return found


def _near_duplicates(left: Examples, right: Examples) -> list[str]:
    return [
        f"[{lang}] {a!r} ~ {b!r} ({_jaccard(a, b):.2f})"
        for lang, texts in left.items()
        for a in sorted(texts)
        for b in sorted(right.get(lang, set()))
        if _jaccard(a, b) >= JACCARD_LIMIT
    ]


SHIPPED = _shipped()


@pytest.mark.parametrize(("one", "other"), list(combinations(sorted(SHIPPED), 2)))
def test_no_example_of_one_intent_nearly_repeats_another_intents(one: str, other: str) -> None:
    assert _near_duplicates(SHIPPED[one], SHIPPED[other]) == []


@pytest.mark.parametrize("intent", sorted(SHIPPED))
def test_every_intent_has_english_examples(intent: str) -> None:
    assert SHIPPED[intent].get("en")


def test_the_check_finds_a_repeated_and_a_nearly_repeated_example() -> None:
    left: Examples = {"en": {"restart my instance", "show my usage"}}
    right: Examples = {"en": {"restart my instance", "please show my usage"}, "hi": {"x"}}
    assert len(_near_duplicates(left, right)) == 2
