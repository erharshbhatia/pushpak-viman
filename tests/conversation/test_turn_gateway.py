"""Turn gateway: coalescing rules and the conversation lease."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

from engine.conversation.turn_gateway import batch_button, batch_text, coalesce
from engine.domain.conversation import ConversationId, TurnDirection, TurnRecord
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue

AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
WINDOW = timedelta(seconds=1.5)


def _turn(
    n: int, *, seconds: float, text: str | None = None, button: str | None = None
) -> TurnRecord:
    content: dict[str, JsonValue] = {"text": text, "button": button}
    return TurnRecord(
        turn_id=TurnId(UUID(int=n)),
        tenant_id="default",
        conversation_id=ConversationId(UUID(int=1)),
        channel="cli",
        direction=TurnDirection.IN,
        content=content,
        created_at=AT + timedelta(seconds=seconds),
        channel_msg_id=f"m{n}",
    )


def test_free_text_turns_within_the_window_are_handled_as_one() -> None:
    batch = coalesce(
        [
            _turn(1, seconds=0, text="my invoice"),
            _turn(2, seconds=1, text="is too high"),
            _turn(3, seconds=5, text="later"),
        ],
        window=WINDOW,
    )
    assert [t.channel_msg_id for t in batch] == ["m1", "m2"]
    assert batch_text(batch) == "my invoice\nis too high"
    assert batch_button(batch) is None


def test_a_new_voice_call_starts_its_own_batch_within_the_window() -> None:
    def voice_turn(n: int, *, seconds: float, call_id: str) -> TurnRecord:
        turn = _turn(n, seconds=seconds, text=f"turn {n}")
        return replace(
            turn,
            channel="voice",
            content={**turn.content, "meta": {"channel": "VOICE", "callId": call_id}},
        )

    first = voice_turn(1, seconds=0, call_id="previous-call")
    same_call = voice_turn(2, seconds=0.1, call_id="previous-call")
    redial = voice_turn(3, seconds=0.2, call_id="new-call")
    assert coalesce([first, same_call, redial], window=WINDOW) == [first, same_call]


def test_a_button_turn_is_always_handled_alone() -> None:
    first = coalesce(
        [_turn(1, seconds=0, button="b"), _turn(2, seconds=0.1, text="x")], window=WINDOW
    )
    stops = coalesce(
        [_turn(1, seconds=0, text="x"), _turn(2, seconds=0.1, button="b")], window=WINDOW
    )
    assert [t.channel_msg_id for t in first] == ["m1"]
    assert batch_button(first) == "b"
    assert [t.channel_msg_id for t in stops] == ["m1"]


def test_nothing_pending_gives_an_empty_batch() -> None:
    assert coalesce([], window=WINDOW) == []


def test_a_voice_language_control_is_not_coalesced_with_workflow_answers() -> None:
    plain = _turn(1, seconds=0, text="yes")
    control = replace(
        _turn(2, seconds=0.1, text="yes"),
        content={"text": "yes", "meta": {"channel": "VOICE", "languageRequest": "hi"}},
    )
    later = _turn(3, seconds=0.2, text="123456")
    assert coalesce([plain, control, later], window=WINDOW) == [plain]
    assert coalesce([control, later], window=WINDOW) == [control]
