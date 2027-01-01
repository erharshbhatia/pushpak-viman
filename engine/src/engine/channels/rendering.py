"""Channel limits and the choice layout every channel shares.

Choices become reply buttons when they fit the channel's button limit, otherwise a list.
Capped lists are paged, with the last row of a page asking for the next one; web lists keep
every choice in one message. The limits default to WhatsApp's (3 buttons, 10 list rows,
20/24/72-character titles and descriptions), the tightest channel we target, so a graph
that renders well on the CLI also fits WhatsApp. The CLI resolves the "more" row locally.
"""

from dataclasses import dataclass
from typing import Literal

from engine.response.composer_types import Choice, OutboundMessage

MORE_PREFIX = "more:"
ELLIPSIS = "…"


@dataclass(frozen=True, slots=True, kw_only=True)
class ChannelLimits:
    max_buttons: int = 3
    button_title_max: int = 20
    max_list_rows: int | None = 10
    """None leaves the full choice list for the browser to render."""
    row_title_max: int = 24
    row_description_max: int = 72
    text_max: int = 4096
    interactive_text_max: int = 1024
    """Longest text that may accompany buttons or a list (WhatsApp drops the options above it)."""
    option_id_max: int = 200


WHATSAPP_LIMITS = ChannelLimits()
WEB_LIMITS = ChannelLimits(max_list_rows=None)
PLATFORM_LIMITS = WHATSAPP_LIMITS
"""Default platform limits; the web channel uses WEB_LIMITS."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LaidOutChoice:
    label: str
    payload: str
    description: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChoiceLayout:
    """How a message's choices are shown on one channel page."""

    style: Literal["none", "buttons", "list"]
    choices: tuple[LaidOutChoice, ...] = ()
    page: int = 0
    page_count: int = 1

    @property
    def has_more(self) -> bool:
        return self.page + 1 < self.page_count


def lay_out_choices(
    message: OutboundMessage, limits: ChannelLimits, *, page: int = 0
) -> ChoiceLayout:
    """Buttons if the choices fit, else one page of a list (the last row pages on)."""
    choices = message.choices
    if not choices:
        return ChoiceLayout(style="none")
    if len(choices) <= limits.max_buttons:
        buttons = tuple(_laid_out(c, limits.button_title_max, None) for c in choices)
        return ChoiceLayout(style="buttons", choices=buttons)
    pages = _pages(choices, limits.max_list_rows)
    index = min(max(page, 0), len(pages) - 1)
    rows = [_laid_out(c, limits.row_title_max, limits.row_description_max) for c in pages[index]]
    if index + 1 < len(pages):
        rows.append(LaidOutChoice(label="More options", payload=more_payload(index + 1)))
    return ChoiceLayout(style="list", choices=tuple(rows), page=index, page_count=len(pages))


def more_payload(page: int) -> str:
    return f"{MORE_PREFIX}{page}"


def parse_more(payload: str) -> int | None:
    """The page a "more options" row asks for, or None if `payload` is not one."""
    if not payload.startswith(MORE_PREFIX):
        return None
    number = payload.removeprefix(MORE_PREFIX)
    return int(number) if number.isdigit() else None


def clip(text: str, limit: int) -> str:
    """`text` cut to `limit` characters, ending in an ellipsis when cut."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: max(limit - 1, 0)].rstrip() + ELLIPSIS


def _pages(choices: tuple[Choice, ...], max_rows: int | None) -> list[tuple[Choice, ...]]:
    if max_rows is None or len(choices) <= max_rows:
        return [choices]
    per_page = max_rows - 1
    return [choices[i : i + per_page] for i in range(0, len(choices), per_page)]


def _laid_out(choice: Choice, title_max: int, description_max: int | None) -> LaidOutChoice:
    description = choice.description
    if description is not None and description_max is not None:
        description = clip(description, description_max)
    elif description_max is None:
        description = None
    return LaidOutChoice(
        label=clip(choice.label, title_max), payload=choice.payload, description=description
    )
