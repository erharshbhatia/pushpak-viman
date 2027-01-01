"""The CLI channel's rendering: plain terminal text with numbered choices (`rengine chat`).

Choices are numbered `1.`, `2.`, …; the customer types a number (or the label) and
`resolve_input` maps it back to the choice's payload, which the chat loop sends as a button
payload so Layer 1 binds it without a model call. A "More options" choice is channel-local:
`resolve_input` returns `NextPage` and the loop re-renders the same message's next page.
Delivery (printing from the outbox) is `cli_delivery.py`.
"""

from dataclasses import dataclass

from engine.channels.port import ChannelRendering
from engine.channels.rendering import (
    WHATSAPP_LIMITS,
    ChannelLimits,
    ChoiceLayout,
    lay_out_choices,
    parse_more,
)
from engine.response.composer_types import OutboundMessage

CLI_CHANNEL = "cli"


@dataclass(frozen=True, slots=True)
class ChoicePayload:
    payload: str


@dataclass(frozen=True, slots=True)
class NextPage:
    page: int


type CliInput = ChoicePayload | NextPage


class CliChannel:
    """Renders messages for a terminal, using the shared (WhatsApp) limits by default so the
    CLI shows what the tightest channel would show."""

    def __init__(self, limits: ChannelLimits = WHATSAPP_LIMITS) -> None:
        self._limits = limits

    @property
    def name(self) -> str:
        return CLI_CHANNEL

    @property
    def limits(self) -> ChannelLimits:
        return self._limits

    def render(self, message: OutboundMessage, *, page: int = 0) -> ChannelRendering:
        layout = lay_out_choices(message, self._limits, page=page)
        lines = [message.text.strip()] if message.text.strip() else []
        if message.link is not None:
            lines.append(f"[{message.link.title}] {message.link.url}")
            if message.link.description:
                lines.append(f"  {message.link.description}")
        lines.extend(_choice_lines(message, layout))
        return ChannelRendering(channel=CLI_CHANNEL, text="\n".join(lines), layout=layout)


def resolve_input(rendering: ChannelRendering, typed: str) -> CliInput | None:
    """What a typed reply selects: a choice number or exact label (case-insensitive).
    None means free text, which goes to the engine as a normal turn."""
    text = typed.strip().lower()
    choices = rendering.layout.choices
    if not text or not choices:
        return None
    chosen = None
    if text.isdigit() and 1 <= int(text) <= len(choices):
        chosen = choices[int(text) - 1]
    else:
        chosen = next((c for c in choices if c.label.strip().lower() == text), None)
    if chosen is None:
        return None
    page = parse_more(chosen.payload)
    return NextPage(page) if page is not None else ChoicePayload(chosen.payload)


def _choice_lines(message: OutboundMessage, layout: ChoiceLayout) -> list[str]:
    if layout.style == "none":
        return []
    lines: list[str] = []
    if layout.style == "list":
        suffix = (
            f" (page {layout.page + 1} of {layout.page_count})" if layout.page_count > 1 else ""
        )
        lines.append(f"{message.list_label}{suffix}:")
    for number, choice in enumerate(layout.choices, start=1):
        line = f"  {number}. {choice.label}"
        if choice.description:
            line += f" — {choice.description}"
        lines.append(line)
    return lines
