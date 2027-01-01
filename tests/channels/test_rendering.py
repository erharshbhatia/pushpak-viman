"""Shared channel limits, choice layout, and paging."""

from pathlib import Path

import pytest

from engine.channels.rendering import (
    WEB_LIMITS,
    WHATSAPP_LIMITS,
    clip,
    lay_out_choices,
    more_payload,
    parse_more,
)
from engine.conversation.messages import load_messages
from engine.conversation.payloads import intent_payload
from engine.conversation.replies import Replies
from engine.response.composer_types import Choice, OutboundMessage
from engine.routing.catalog import IntentEntry

CONVERSATION_CONFIG = Path(__file__).parents[2] / "config" / "conversation"


def message(count: int) -> OutboundMessage:
    return OutboundMessage(
        text="Pick one",
        choices=tuple(Choice(label=f"Option {i}", payload=f"p{i}") for i in range(1, count + 1)),
    )


def test_no_choices_no_layout() -> None:
    assert lay_out_choices(OutboundMessage(text="hi"), WHATSAPP_LIMITS).style == "none"


def test_up_to_three_choices_are_buttons() -> None:
    layout = lay_out_choices(message(3), WHATSAPP_LIMITS)
    assert layout.style == "buttons"
    assert [c.payload for c in layout.choices] == ["p1", "p2", "p3"]


def test_four_to_ten_choices_are_one_list_page() -> None:
    layout = lay_out_choices(message(10), WHATSAPP_LIMITS)
    assert (layout.style, len(layout.choices), layout.page_count, layout.has_more) == (
        "list",
        10,
        1,
        False,
    )


def test_more_than_ten_choices_are_paged_with_a_more_row() -> None:
    first = lay_out_choices(message(12), WHATSAPP_LIMITS)
    assert len(first.choices) == 10
    assert first.choices[-1].payload == more_payload(1)
    assert first.has_more
    second = lay_out_choices(message(12), WHATSAPP_LIMITS, page=1)
    assert [c.payload for c in second.choices] == ["p10", "p11", "p12"]
    assert not second.has_more


@pytest.mark.parametrize("count", [13, 25])
def test_web_lists_keep_every_choice_in_one_page(count: int) -> None:
    reply = message(count)

    layout = lay_out_choices(reply, WEB_LIMITS)

    assert layout.style == "list"
    assert [choice.payload for choice in layout.choices] == [
        choice.payload for choice in reply.choices
    ]
    assert layout.page_count == 1
    assert not layout.has_more


def test_out_of_range_pages_are_clamped() -> None:
    assert lay_out_choices(message(12), WHATSAPP_LIMITS, page=9).page == 1


def test_titles_and_descriptions_are_clipped_to_the_limits() -> None:
    long = OutboundMessage(
        text="x", choices=(Choice(label="A very long button title here", payload="a"),)
    )
    assert lay_out_choices(long, WHATSAPP_LIMITS).choices[0].label == "A very long button…"
    rows = OutboundMessage(
        text="x",
        choices=tuple(
            Choice(
                label="Row title that is too long to fit", payload=f"r{i}", description="d" * 100
            )
            for i in range(4)
        ),
    )
    row = lay_out_choices(rows, WHATSAPP_LIMITS).choices[0]
    assert len(row.label) == WHATSAPP_LIMITS.row_title_max
    assert row.description is not None
    assert len(row.description) == WHATSAPP_LIMITS.row_description_max


@pytest.mark.parametrize(("payload", "page"), [("more:2", 2), ("more:x", None), ("p1", None)])
def test_parse_more(payload: str, page: int | None) -> None:
    assert parse_more(payload) == page


def test_clip_collapses_whitespace() -> None:
    assert clip("a   b", 10) == "a b"


def _menu(count: int) -> OutboundMessage:
    """`Replies.menu` over `count` intents: the first has a long menu label, the
    rest none, so (on the menu: they declare a menu button) they keep their graph's title."""
    entries = [
        IntentEntry(
            intent=f"I{i}",
            description="d",
            graph=f"g{i}@1",
            graph_id=f"g{i}",
            title=f"Workflow {i}",
            menu_label="Report Node Down/Network Issue" if i == 0 else None,
            buttons=(f"menu.i{i}",),
        )
        for i in range(count)
    ]
    return Replies(load_messages(CONVERSATION_CONFIG)).menu(entries)


def test_a_menu_label_is_laid_out_within_each_choice_style() -> None:
    """Up to three menu choices are buttons (20 characters on WhatsApp), more are
    list rows (24); a label without a menu label shows the graph's title."""
    buttons = lay_out_choices(_menu(2), WHATSAPP_LIMITS)
    rows = lay_out_choices(_menu(4), WHATSAPP_LIMITS)

    assert buttons.style == "buttons"
    assert [c.label for c in buttons.choices] == ["Report Node Down/Ne…", "Workflow 1"]
    assert rows.style == "list"
    assert rows.choices[0].label == "Report Node Down/Networ…"
    assert rows.choices[0].payload == intent_payload("I0")
