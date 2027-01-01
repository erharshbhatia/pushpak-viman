"""Form before meaning: only taps, option numbers and exact labels skip the
model; words are never matched."""

from uuid import uuid4

import pytest

from engine.conversation.form_match import (
    FormKind,
    PendingQuestion,
    match_form,
    pick_option,
    typed_text,
)
from engine.conversation.payloads import (
    HAZARD_PAYLOAD,
    ConversationPayload,
    PayloadKind,
    objective_payload,
)
from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage
from engine.domain.traversal import TraversalId
from engine.domain.turn import Turn, TurnId
from engine.response.composer_types import ButtonPayload

RUN = TraversalId(uuid4())
CONFIRM = NeedInput(
    node_id="confirm_pay",
    node_type="CONFIRM",
    prompt=RenderedMessage(response_id="r", text="Pay now?"),
    options=(ChoiceOption(id="yes", label="Yes"), ChoiceOption(id="no", label="No")),
)
PENDING = PendingQuestion(question=CONFIRM, traversal_id=RUN)


def turn(text: str | None = None, button: str | None = None) -> Turn:
    return Turn(id=TurnId(uuid4()), text=text, button=button)


@pytest.mark.parametrize("text", ["1", "Yes", " yes! ", "YES."])
def test_an_option_number_or_its_exact_label_is_matched(text: str) -> None:
    match = match_form(turn(text), PENDING)
    assert match is not None
    assert match.kind is FormKind.OPTION
    assert (match.traversal_id, match.node_id, match.option_id) == (RUN, "confirm_pay", "yes")


@pytest.mark.parametrize("text", ["haan", "yes please", "y", "ok", "3", "0", "sure, go ahead"])
def test_words_and_numbers_out_of_range_are_left_to_the_model(text: str) -> None:
    assert match_form(turn(text), PENDING) is None


def test_nothing_is_matched_without_a_pending_question() -> None:
    assert match_form(turn("yes"), None) is None


def test_a_graph_button_is_matched_whatever_is_pending() -> None:
    payload = ButtonPayload(traversal_id=RUN, node_id="pick", option_id="b").encode()
    match = match_form(turn(button=payload), None)
    assert match is not None
    assert (match.kind, match.node_id, match.option_id) == (FormKind.BUTTON, "pick", "b")


def test_conversation_payloads() -> None:
    objective = uuid4()
    hazard = match_form(turn(button=HAZARD_PAYLOAD), PENDING)
    intent = match_form(turn(button=ConversationPayload(PayloadKind.INTENT, "pay").encode()), None)
    yes = match_form(turn(button=objective_payload(PayloadKind.CONTINUE, objective)), None)
    no = match_form(turn(button=objective_payload(PayloadKind.LEAVE, objective)), None)
    assert hazard is not None
    assert hazard.kind is FormKind.HAZARD
    assert intent is not None
    assert (intent.kind, intent.argument) == (FormKind.INTENT, "pay")
    assert yes is not None
    assert (yes.kind, yes.accept, yes.objective) == (FormKind.ANSWER, True, objective)
    assert no is not None
    assert (no.accept, no.objective) == (False, objective)


def test_a_button_id_that_is_not_ours_is_typed_text() -> None:
    sent = turn(button="Yes")
    assert typed_text(sent) == "Yes"
    match = match_form(sent, PENDING)
    assert match is not None
    assert match.option_id == "yes"
    assert typed_text(turn(button=HAZARD_PAYLOAD)) is None


def test_a_long_message_is_never_matched_by_form() -> None:
    assert match_form(turn("yes " * 80), PENDING) is None


def test_a_bare_number_is_no_option_where_numbers_are_off() -> None:
    """Review A-2: at a confirmation that gates a write a digit never consents."""
    options = (ChoiceOption(id="yes", label="Yes"), ChoiceOption(id="no", label="No"))
    assert pick_option("1", options) == "yes"
    assert pick_option("1", options, numbered=False) is None
    assert pick_option("Yes", options, numbered=False) == "yes"
