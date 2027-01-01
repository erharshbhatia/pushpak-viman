"""Safety screen lexicon layer."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from engine.conversation.safety import (
    SafetyLexicon,
    SafetyScreen,
    load_lexicon,
    load_safety_screen,
    normalize,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LEXICON_DIR = REPO_ROOT / "config" / "safety"
SCREEN = load_safety_screen(LEXICON_DIR)


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("There is smoke coming from the server cabinet", "smoke"),
        ("sparks near the PDU!!", "sparks"),
        ("my colleague GOT A SHOCK from the rack", "shock"),
        ("burning smell in the cold aisle", "fire"),
        ("the server is burning", "fire"),
        ("burning plastic smell, please help", "fire"),
        ("A live wire is hanging by the door", "shock"),
        ("there is an exposed wire next to cage 4", "shock"),
        ("FIIIRE in hall 2", "fire"),
        ("someone was electrocuted", "shock"),
        ("it's sparking", "sparks"),
        ("Smoke.", "smoke"),
    ],
)
def test_hazard_phrases_are_detected(text: str, category: str) -> None:
    result = SCREEN.screen(text)
    assert result.hazard
    assert category in {match.category for match in result.matched}


@pytest.mark.parametrize(
    "text",
    [
        "I want to check my GPU usage",
        "my ID is acct-1001",
        "yes",
        "the amount looks shocking high",  # "shocking" is not "shock": whole words only
        "please firewall my account",
        "",
        "   ",
    ],
)
def test_ordinary_turns_are_not_hazards(text: str) -> None:
    assert not SCREEN.screen(text).hazard


def test_the_bundled_english_lexicon_loads() -> None:
    lexicon = load_lexicon(LEXICON_DIR / "lexicon.en.yaml")
    assert lexicon.language == "en"
    assert {"fire", "sparks", "shock", "smoke"} <= set(lexicon.categories)
    assert SCREEN.languages == frozenset({"en", "hi", "bn"})


def test_normalization_folds_case_accents_punctuation_and_repeats() -> None:
    assert normalize("  Smoooke!!  café—FIRE ") == "smoke cafe fire"


def test_every_loaded_language_is_screened() -> None:
    other = SafetyLexicon(language="xx", version=1, categories={"fire": ("aag",)})
    screen = SafetyScreen([load_lexicon(LEXICON_DIR / "lexicon.en.yaml"), other])
    result = screen.screen("ghar mein aag lagi hai")
    assert [(m.language, m.phrase) for m in result.matched] == [("xx", "aag")]


def test_a_malformed_lexicon_is_a_startup_error(tmp_path: Path) -> None:
    (tmp_path / "lexicon.en.yaml").write_text(
        "language: en\nversion: 1\ncategories: {}\n", encoding="utf-8"
    )
    with pytest.raises(ValidationError):
        load_safety_screen(tmp_path)


def test_a_missing_lexicon_directory_is_a_startup_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_safety_screen(tmp_path)


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("सर्वर रूम में आग लग गई है", "fire"),
        ("हॉल में धुआं भर गया", "smoke"),
        ("मुझे करंट लगा", "shock"),
        ("रैक के पास नंगा तार है", "shock"),
        ("पैनल से चिंगारी निकल रही है", "sparks"),
        ("server room me aag lag gayi", "fire"),
        ("rack se current lag raha hai", "shock"),
        ("yahan nanga taar latak raha hai", "shock"),
        ("সার্ভার রুমে আগুন লেগেছে", "fire"),
        ("হলে ধোঁয়া বেরোচ্ছে", "smoke"),
        ("আমার কারেন্ট লেগেছে", "shock"),
        ("র‍্যাকের পাশে খোলা তার আছে", "shock"),
        ("server room e agun legeche", "fire"),
        ("rack er pashe khola tar ache", "shock"),
    ],
)
def test_hindi_and_bengali_hazards_are_detected(text: str, category: str) -> None:
    result = SCREEN.screen(text)
    assert category in {match.category for match in result.matched}


@pytest.mark.parametrize(
    "text",
    [
        "आगे बताइए",  # "आगे" (ahead) is not "आग" (fire): vowel marks are part of the word
        "मेरा खर्च कितना है",
        "सर्वर चालू नहीं हो रहा है",
        "aage batao",
        "current usage kitna hai",
        "ticket number kya hai",
        "আমার খরচ কত",
        "আগে বলুন",
        "current usage dekhao",
        "What is my current usage",
    ],
)
def test_ordinary_hindi_and_bengali_turns_are_not_hazards(text: str) -> None:
    assert not SCREEN.screen(text).hazard
