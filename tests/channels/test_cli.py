"""CLI channel rendering: numbered choices, link cards, paging, input resolution."""

from engine.channels.cli import ChoicePayload, CliChannel, NextPage, resolve_input
from engine.channels.port import ChannelAdapter, ChannelRegistry, UnknownChannel
from engine.response.composer_types import Choice, LinkCard, OutboundMessage

CLI = CliChannel()


def test_cli_is_a_channel_adapter_and_registers() -> None:
    adapter: ChannelAdapter = CLI
    registry = ChannelRegistry([adapter])
    assert registry.get("cli") is CLI
    try:
        registry.get("whatsapp")
    except UnknownChannel:
        pass
    else:
        raise AssertionError("expected UnknownChannel")


def test_buttons_render_as_numbered_choices() -> None:
    message = OutboundMessage(
        text="Pay now?",
        choices=(Choice(label="Yes", payload="py"), Choice(label="No", payload="pn")),
    )
    rendering = CLI.render(message)
    assert rendering.text == "Pay now?\n  1. Yes\n  2. No"
    assert resolve_input(rendering, "2") == ChoicePayload("pn")
    assert resolve_input(rendering, "yes") == ChoicePayload("py")
    assert resolve_input(rendering, "maybe later") is None


def test_a_long_list_pages_and_more_is_channel_local() -> None:
    choices = tuple(
        Choice(label=f"Item {i}", payload=f"p{i}", description=f"d{i}") for i in range(1, 13)
    )
    message = OutboundMessage(text="Which one?", choices=choices, list_label="Items")
    first = CLI.render(message)
    lines = first.text.splitlines()
    assert lines[:3] == ["Which one?", "Items (page 1 of 2):", "  1. Item 1 — d1"]
    assert lines[-1] == "  10. More options"
    assert resolve_input(first, "10") == NextPage(1)
    second = CLI.render(message, page=1)
    assert second.text.splitlines()[1:] == [
        "Items (page 2 of 2):",
        "  1. Item 10 — d10",
        "  2. Item 11 — d11",
        "  3. Item 12 — d12",
    ]
    assert resolve_input(second, "1") == ChoicePayload("p10")


def test_a_link_card_prints_title_url_and_description() -> None:
    message = OutboundMessage(
        text="Use this link.",
        link=LinkCard(
            url="https://pay.example.test/x", title="Open link", description="Valid 15 minutes"
        ),
    )
    assert (
        CLI.render(message).text
        == "Use this link.\n[Open link] https://pay.example.test/x\n  Valid 15 minutes"
    )


def test_text_without_choices_resolves_nothing() -> None:
    assert resolve_input(CLI.render(OutboundMessage(text="Hello")), "1") is None
