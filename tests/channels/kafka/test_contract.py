"""The platform's Kafka contract: their JSON in, ours out (lean v1)."""

import json
from datetime import UTC, datetime
from uuid import UUID

import pytest

from engine.channels.kafka import contract
from engine.channels.kafka.contract import (
    Unsupported,
    digits,
    outbound_record,
    parse_inbound,
    session_mobile_record,
)
from engine.conversation.turn_gateway import InboundMessage

CHANNELS = {"WHATSAPP": "whatsapp", "VOICE": "voice", "WEB": "webchat"}
MSG = "0b2f3c4d-1111-4222-8333-444455556666"
USER = "11111111-2222-4333-8444-555566667777"
SESSION = "99999999-8888-4777-8666-555544443333"
HEADERS = {
    "eventId": b"evt-1",
    "eventType": b"message.inbound",
    "correlationId": b"corr-1",
}


def _inbound(**overrides: object) -> bytes:
    body: dict[str, object] = {
        "messageId": MSG,
        "userId": USER,
        "channel": "WHATSAPP",
        "address": "+915550000001",
        "content": {"type": "TEXT", "text": "I want to pay my invoice"},
        "externalMessageId": "wamid.ABC",
        "callId": None,
        "language": "en",
        "sentAt": "2026-11-22T10:15:30.123Z",
        "receivedAt": "2026-11-22T10:15:30.456Z",
        "sessionId": SESSION,
        "mobileNumber": "915550000001",
        "somethingNew": {"ignored": True},
    }
    body.update(overrides)
    return json.dumps(body).encode()


def _parsed(body: bytes, headers: dict[str, bytes] | None = None) -> InboundMessage:
    result = parse_inbound(body, HEADERS if headers is None else headers, CHANNELS)
    assert isinstance(result, InboundMessage)
    return result


def test_whatsapp_text_maps_to_an_engine_message_keyed_by_the_mobile_number() -> None:
    message = _parsed(_inbound())
    assert (message.channel, message.contact_channel) == ("whatsapp", "WHATSAPP")
    assert message.user_key == "915550000001"
    assert message.channel_msg_id == MSG
    assert message.text == "I want to pay my invoice"
    assert message.button is None
    assert message.mobile is None
    assert message.verified_channel_session_id == UUID(SESSION)
    assert message.metadata == {
        "userId": USER,
        "sessionId": SESSION,
        "messageId": MSG,
        "eventId": "evt-1",
        "correlationId": "corr-1",
        "channel": "WHATSAPP",
        "callId": None,
        "language": "en",
        "mobileNumber": "915550000001",
    }


def test_whatsapp_routes_by_the_sender_address_and_preserves_a_matching_legacy_key() -> None:
    overridden = _parsed(_inbound(address="6000000001", mobileNumber="6000000002"))
    legacy = _parsed(_inbound(address="+916000000001", mobileNumber="6000000001"))
    assert overridden.user_key == "916000000001"
    assert legacy.user_key == "6000000001"


def test_a_tapped_option_arrives_as_the_button_payload() -> None:
    body = _inbound(
        content={"type": "INTERACTIVE", "reply": {"id": "re1:abc:n:yes", "title": "Yes"}}
    )
    message = _parsed(body)
    assert message.button == "re1:abc:n:yes"
    assert message.text is None


def test_web_chat_is_keyed_by_user_id_even_when_the_mobile_is_known() -> None:
    anonymous = _parsed(_inbound(channel="WEB", address="sess-1", mobileNumber=None))
    known = _parsed(_inbound(channel="WEB", address="sess-1", mobileNumber="+91 55500 00001"))
    assert anonymous.user_key == known.user_key == USER
    assert (anonymous.channel, anonymous.contact_channel) == ("webchat", "WEB")
    assert anonymous.mobile is None
    assert known.mobile == "915550000001"
    assert known.verified_channel_session_id is None


def test_voice_without_a_mobile_falls_back_to_the_address_digits() -> None:
    message = _parsed(_inbound(channel="VOICE", mobileNumber=None, callId="call-7"))
    assert message.user_key == "915550000001"
    assert message.metadata["callId"] == "call-7"
    assert message.verified_channel_session_id is None


def test_voice_language_controls_preserve_the_requested_and_effective_languages() -> None:
    message = _parsed(_inbound(channel="VOICE", languageRequest="hi-IN", effectiveLanguage="bn"))
    assert message.metadata["languageRequest"] == "hi-IN"
    assert message.metadata["effectiveLanguage"] == "bn"


def test_an_accepted_reply_language_and_conversation_scope_are_additive_wire_fields() -> None:
    record = outbound_record(
        message_id=UUID(int=1),
        user_id=USER,
        in_reply_to=MSG,
        correlation_id=None,
        text="From now on I'll reply in Bengali.",
        options=[],
        created_at=datetime(2026, 11, 22, tzinfo=UTC),
        event_id=UUID(int=2),
        customer_language="en",
        reply_language="bn",
        conversation_id=UUID(int=3),
    )
    body = json.loads(record.body)
    assert body["replyLanguage"] == "bn"
    assert body["customerLanguage"] == "en"
    assert body["conversationId"] == str(UUID(int=3))


def test_unreadable_or_unsupported_records_are_reported_not_raised() -> None:
    cases = [
        parse_inbound(b"not json", HEADERS, CHANNELS),
        parse_inbound(None, HEADERS, CHANNELS),
        parse_inbound(_inbound(), {"eventType": b"message.delivered"}, CHANNELS),
        parse_inbound(_inbound(channel="EMAIL"), HEADERS, CHANNELS),
        parse_inbound(_inbound(content={"type": "IMAGE"}), HEADERS, CHANNELS),
        parse_inbound(_inbound(messageId="nope"), HEADERS, CHANNELS),
    ]
    assert all(isinstance(case, Unsupported) for case in cases)
    for case in cases:
        assert isinstance(case, Unsupported)
        assert "5550000001" not in case.reason


def test_outbound_record_has_their_shape_headers_and_key() -> None:
    record = outbound_record(
        message_id=UUID(int=1),
        user_id=USER,
        in_reply_to=MSG,
        correlation_id="corr-1",
        text="Pick one",
        options=[("a", "Alpha", None), ("b", "Beta", "The second one")],
        created_at=datetime(2026, 11, 22, 10, 16, tzinfo=UTC),
        event_id=UUID(int=2),
    )
    assert record.key == USER
    assert record.headers == {
        "eventId": str(UUID(int=2)).encode(),
        "eventType": b"message.outbound",
        "correlationId": b"corr-1",
    }
    assert json.loads(record.body) == {
        "messageId": str(UUID(int=1)),
        "userId": USER,
        "inReplyTo": MSG,
        "content": {
            "type": "INTERACTIVE",
            "text": "Pick one",
            "options": [
                {"id": "a", "title": "Alpha"},
                {"id": "b", "title": "Beta", "description": "The second one"},
            ],
        },
        "createdAt": "2026-11-22T10:16:00Z",
    }


def test_plain_text_is_type_text_with_no_options() -> None:
    record = outbound_record(
        message_id=UUID(int=1),
        user_id=USER,
        in_reply_to=None,
        correlation_id=None,
        text="hi",
        options=[],
        created_at=datetime(2026, 11, 22, tzinfo=UTC),
        event_id=UUID(int=2),
    )
    body = json.loads(record.body)
    assert body["content"] == {"type": "TEXT", "text": "hi", "options": []}
    assert "inReplyTo" not in body
    assert "correlationId" not in record.headers


def test_session_mobile_number_updated_record() -> None:
    record = session_mobile_record(
        session_id=SESSION,
        user_id=USER,
        mobile_number="915550000001",
        correlation_id=None,
        event_id=UUID(int=3),
    )
    assert record.key == USER
    assert record.headers["eventType"] == b"session.mobile_number_updated"
    assert json.loads(record.body) == {
        "sessionId": SESSION,
        "userId": USER,
        "mobileNumber": "915550000001",
    }


def test_digits_strips_formatting() -> None:
    assert digits("+91 (55500) 00001") == "915550000001"


def test_bengali_and_devanagari_digits_in_a_message_arrive_as_ascii_digits() -> None:
    bengali = _parsed(_inbound(content={"type": "TEXT", "text": "আমার নম্বর ৫৫৫০১২৩৪৫৬৭"}))
    hindi = _parsed(_inbound(content={"type": "TEXT", "text": "मेरा नंबर ५५५०१२३४५६७"}))
    assert bengali.text == "আমার নম্বর 55501234567"
    assert hindi.text == "मेरा नंबर 55501234567"


def test_the_voice_language_goes_on_the_record_only_when_it_is_given() -> None:
    def record(**voice: object) -> dict[str, object]:
        built = outbound_record(
            message_id=UUID(int=1),
            user_id=USER,
            in_reply_to=MSG,
            correlation_id=None,
            text="ঠিক আছে।",
            options=[],
            created_at=datetime(2026, 11, 22, tzinfo=UTC),
            event_id=UUID(int=2),
            **voice,  # type: ignore[arg-type]
        )
        body: dict[str, object] = json.loads(built.body)
        return body

    assert "voice" not in record()
    assert record(voice_language="bn-IN")["voice"] == {"language": "bn-IN"}
    assert record(voice_language="en-IN", end_call=True)["voice"] == {
        "endCall": True,
        "language": "en-IN",
    }
    assert record(end_call=True)["voice"] == {"endCall": True}


def test_the_said_language_and_script_are_optional_top_level_wire_fields() -> None:
    # What the speaking step really wrote this record's text in. Both are left out
    # when not given, so a platform that does not know them sees the record it always saw.
    def body(said_language: str | None = None, said_script: str | None = None) -> dict[str, object]:
        record = outbound_record(
            message_id=UUID(int=1),
            user_id=USER,
            in_reply_to=MSG,
            correlation_id=None,
            text="Aapka kaam ho gaya.",
            options=[],
            created_at=datetime(2026, 12, 19, tzinfo=UTC),
            event_id=UUID(int=2),
            said_language=said_language,
            said_script=said_script,
        )
        parsed = json.loads(record.body)
        assert isinstance(parsed, dict)
        return parsed

    latin = body(said_language="hi", said_script="latin")
    assert (latin["saidLanguage"], latin["saidScript"]) == ("hi", "latin")
    native = body(said_language="bn")
    assert native["saidLanguage"] == "bn"
    assert "saidScript" not in native
    plain = body()
    assert "saidLanguage" not in plain
    assert "saidScript" not in plain
    assert set(latin) - set(plain) == {"saidLanguage", "saidScript"}


# --- ids and timings for the turn's trace ---------------------------------------------------


def test_the_trace_facts_are_the_ids_without_any_personal_data() -> None:
    message = _parsed(_inbound(channel="VOICE", callId="CA42", language="hi"))
    assert message.trace == {
        "message_id": MSG,
        "correlation_id": "corr-1",
        "event_id": "evt-1",
        "call_id": "CA42",
        "session_id": SESSION,
        "language": "hi",
        "platform_channel": "VOICE",
    }
    assert "915550000001" not in json.dumps(message.trace)
    assert USER not in json.dumps(message.trace)


def test_ids_the_platform_did_not_send_are_left_out() -> None:
    message = _parsed(_inbound(language=None, sessionId=None), headers={})
    assert message.trace == {"message_id": MSG, "platform_channel": "WHATSAPP"}


def test_channel_timings_are_copied_as_numbers_whatever_their_names() -> None:
    message = _parsed(
        _inbound(
            timings={"sttMs": 180, "eouMs": 412.5, "note": "slow", "ok": True},
            metadata={
                "translationMs": 95,
                "timings": {"ttsFirstAudioMs": 310, "sttMs": 1},
                "agent": "voice-1",
            },
        )
    )
    timings = {k: v for k, v in message.trace.items() if k.startswith("voice.")}
    assert timings == {
        "voice.sttMs": 180,
        "voice.eouMs": 412.5,
        "voice.translationMs": 95,
        "voice.ttsFirstAudioMs": 310,
    }
    assert "timings" not in message.metadata


def test_timings_of_the_wrong_shape_are_ignored_not_refused() -> None:
    message = _parsed(_inbound(timings={"bad name!": 3, "x" * 60: 4}, metadata={"timings": [1]}))
    assert not any(name.startswith("voice.") for name in message.trace)
    many = _parsed(_inbound(timings={f"t{i}": i for i in range(40)}))
    assert sum(name.startswith("voice.") for name in many.trace) == 16


@pytest.mark.parametrize(
    "extra",
    [
        {"metadata": "x"},
        {"metadata": []},
        {"metadata": 7},
        {"timings": [1]},
        {"timings": "12"},
        {"timings": None, "metadata": None},
        {"metadata": {"timings": "soon", "sttMs": {"nested": 1}}},
    ],
)
def test_timings_or_metadata_that_are_not_objects_never_refuse_the_message(
    extra: dict[str, object],
) -> None:
    message = _parsed(_inbound(**extra))
    assert message.text == "I want to pay my invoice"
    assert not any(name.startswith("voice.") for name in message.trace)


def test_a_number_too_large_to_be_a_timing_is_ignored_and_never_raises() -> None:
    huge = int("9" * 400)
    message = _parsed(
        _inbound(
            timings={"sttMs": huge, "eouMs": -huge, "okMs": 12},
            metadata={"llmMs": 1e300, "timings": {"ttsMs": huge}},
        )
    )
    timings = {k: v for k, v in message.trace.items() if k.startswith("voice.")}
    assert timings == {"voice.okMs": 12}


def test_a_failure_reading_timings_leaves_the_message_and_its_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_wire: object) -> dict[str, int | float]:
        raise RuntimeError("timings broke")

    monkeypatch.setattr(contract, "_timings", broken)
    message = _parsed(_inbound(timings={"sttMs": 180}))
    assert message.trace["message_id"] == MSG
    assert not any(name.startswith("voice.") for name in message.trace)
