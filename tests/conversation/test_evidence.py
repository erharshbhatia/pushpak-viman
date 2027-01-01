"""The quote check in any script: `said_in` and `part_of` compare words, never
meaning, and the same letters in another Unicode encoding are the same words."""

import unicodedata

import pytest

from engine.conversation.evidence import part_of, said_in, words

BN = "এরপর চালানটাও দেখতে চাই"
HI = "इसके बाद चालान भी देखना है"
ZWNJ = "\u200c"
ZWJ = "\u200d"


def nfd(text: str) -> str:
    return unicodedata.normalize("NFD", text)


@pytest.mark.parametrize(
    ("quote", "text"),
    [
        ("after this", "after this I also want to see my invoice"),
        ("এরপর", BN),
        ("চালানটাও", BN),
        ("इसके बाद", HI),
        ("iske baad", "iske baad invoice bhi dekhna hai"),
    ],
    ids=["en", "bn-word", "bn-suffixed-word", "hi-devanagari", "hi-latin"],
)
def test_a_quoted_part_of_the_message_is_part_of_it_in_any_script(quote: str, text: str) -> None:
    assert said_in(quote, text)
    assert part_of(quote, text)


@pytest.mark.parametrize("text", [BN, HI], ids=["bn", "hi"])
def test_the_whole_message_is_said_but_not_a_part_of_it(text: str) -> None:
    assert said_in(text, text)
    assert not part_of(text, text)


def test_a_quote_in_another_unicode_form_is_the_same_words() -> None:
    """Bengali "ো" (U+09CB) is also written as "ে" + "া"; Devanagari "क़" (U+0958) as "क" +
    nukta. A model may copy either form."""
    bengali = "বোঝা গেল, এরপর চালানটাও দেখতে চাই"
    assert nfd(bengali) != bengali
    assert part_of(nfd("বোঝা গেল"), bengali)
    assert part_of("বোঝা গেল", nfd(bengali))
    hindi = "\u0958र्ज़ के बाद चालान भी देखना है"
    decomposed = "\u0915\u093cर्ज़ के बाद"
    assert decomposed != hindi[: len(decomposed)]
    assert part_of(decomposed, hindi)


def test_zero_width_joiners_do_not_split_or_change_a_word() -> None:
    """Bengali and Devanagari text often carries invisible joiners a copied quote drops (or
    adds); they are not letters."""
    joined = f"এরপর চালান{ZWNJ}টাও দেখতে চাই"
    assert part_of("এরপর চালানটাও", joined)
    assert part_of(f"এরপর চালান{ZWJ}টাও", BN)
    assert words(joined) == words(BN)


def test_script_punctuation_around_words_is_ignored() -> None:
    """The danda (।) ends a sentence in Bengali and Devanagari, like a full stop."""
    assert part_of("এরপর", "এরপর। চালানটাও দেখতে চাই।")
    assert part_of("इसके बाद", "इसके बाद। चालान भी देखना है।")


def test_words_of_another_script_are_not_the_quote() -> None:
    assert not said_in("এরপর", HI)
    assert not part_of("इसके बाद", BN)
    assert not said_in("চালান", BN)  # a part of a word is not a word of the message
