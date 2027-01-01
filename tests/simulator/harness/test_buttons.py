"""Button presses resolve to the payload of a button the customer was shown (Layer 1)."""

from uuid import UUID

from engine.conversation.payloads import intent_payload
from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage
from engine.domain.traversal import TraversalId
from engine.response.composer_types import ButtonPayload
from simulator.driver import ActionFailed
from simulator.harness.buttons import ShownChoice, resolve_button

TRAVERSAL = TraversalId(UUID(int=7))


def _graph_choice(option: str, label: str) -> ShownChoice:
    payload = ButtonPayload(traversal_id=TRAVERSAL, node_id="pick_instance", option_id=option)
    return ShownChoice(label, payload.encode())


def _question(*options: str) -> NeedInput:
    return NeedInput(
        node_id="confirm_restart",
        node_type="CONFIRM",
        prompt=RenderedMessage(response_id="confirm_restart", text="Restart?", mode="TEMPLATE"),
        options=tuple(ChoiceOption(id=o, label=o.title()) for o in options),
    )


def test_option_id_of_a_shown_graph_choice() -> None:
    shown = [
        _graph_choice("gpu-a-01", "gpu-a-01 (H100)"),
        _graph_choice("gpu-a-02", "gpu-a-02 (A100)"),
    ]

    payload = resolve_button("gpu-a-02", shown=shown, pending=None)

    assert payload == shown[1].payload


def test_menu_intent_and_label_match() -> None:
    shown = [ShownChoice("Usage and cost", intent_payload("USAGE_AND_COST"))]

    assert resolve_button("USAGE_AND_COST", shown=shown, pending=None) == intent_payload(
        "USAGE_AND_COST"
    )
    assert resolve_button("usage and cost", shown=shown, pending=None) == intent_payload(
        "USAGE_AND_COST"
    )


def test_an_id_match_wins_over_a_label_match() -> None:
    shown = [ShownChoice("yes", intent_payload("OTHER")), _graph_choice("yes", "Yes please")]

    assert resolve_button("yes", shown=shown, pending=None) == shown[1].payload


def test_pending_question_options_when_nothing_matching_was_shown() -> None:
    payload = resolve_button("yes", shown=[], pending=(TRAVERSAL, _question("yes", "no")))

    assert isinstance(payload, str)
    decoded = ButtonPayload.decode(payload)
    assert decoded is not None
    assert (decoded.node_id, decoded.option_id) == ("confirm_restart", "yes")


def test_a_button_not_on_offer_is_refused_with_what_was_shown() -> None:
    refused = resolve_button(
        "maybe", shown=[_graph_choice("a", "A")], pending=(TRAVERSAL, _question("yes", "no"))
    )

    assert isinstance(refused, ActionFailed)
    assert refused.reason == "button 'maybe' is not on offer (buttons shown: a, yes, no)"
