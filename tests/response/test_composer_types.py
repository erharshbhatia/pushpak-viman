"""Outbound message model and the button payload codec."""

from uuid import UUID

import pytest
from pydantic import ValidationError

from engine.response.composer_types import (
    PAYLOAD_MAX_CHARS,
    ButtonPayload,
    Choice,
    LinkCard,
    OutboundMessage,
    PayloadTooLong,
)

TRAVERSAL = UUID("01923f4e-0000-7000-8000-000000000001")


def test_payload_round_trips_and_keeps_colons_in_option_ids() -> None:
    payload = ButtonPayload(traversal_id=TRAVERSAL, node_id="pick_item", option_id="a:b:c")
    decoded = ButtonPayload.decode(payload.encode())
    assert decoded == payload
    assert decoded is not None
    assert decoded.traversal == TRAVERSAL


@pytest.mark.parametrize(
    "raw",
    [
        "yes",
        "re1:nothex:node:x",
        "re2:" + TRAVERSAL.hex + ":node:x",
        "re1:" + TRAVERSAL.hex + ":bad-node:x",
        "re1:" + TRAVERSAL.hex + ":node:",
    ],
)
def test_foreign_or_malformed_payloads_decode_to_none(raw: str) -> None:
    assert ButtonPayload.decode(raw) is None


def test_an_overlong_payload_is_refused() -> None:
    payload = ButtonPayload(traversal_id=TRAVERSAL, node_id="n", option_id="x" * PAYLOAD_MAX_CHARS)
    with pytest.raises(PayloadTooLong):
        payload.encode()


def test_a_message_has_choices_or_a_link_not_both() -> None:
    with pytest.raises(ValidationError):
        OutboundMessage(
            text="pick",
            choices=(Choice(label="A", payload="a"),),
            link=LinkCard(url="https://example.test", title="Open"),
        )
    with pytest.raises(ValidationError):
        OutboundMessage(text="  ")
