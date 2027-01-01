"""How a customer's mood changes the wording of a model-written reply: the section
added to a phrasing prompt. The hints are configuration (`config/conversation/sentiment.yaml`);
the checks on the written text are the same with or without them."""

from collections.abc import Sequence

TONE_SUFFIX = "+tone1"
"""Added to a prompt version when the section is present."""


def tone_section(hints: Sequence[str]) -> str:
    """Empty without hints, so an ordinary message gets the unchanged prompt."""
    if not hints:
        return ""
    return (
        "\nHow to sound this time:\n"
        + "\n".join(f"- {hint}" for hint in hints)
        + "\nThis is about wording only. What the text is for and every rule above stay the same: "
        "add no fact, amount, status, promise or decision because of it, and do not tell "
        "the customer how they feel.\n"
    )
