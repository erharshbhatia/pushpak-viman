"""The pure side of `lane_end`: which messages of a background
run are its own (never its questions), keyed as the runtime keyed them; when a run ended at
the expiry of a question nobody saw; where such a request waits; held lines added once."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from engine.conversation.lane_end import (
    expired_unseen,
    run_messages,
    to_queue_front,
    with_lines,
)
from engine.conversation.messages import load_messages
from engine.conversation.placed_keep import placed_answers, placed_confirm
from engine.conversation.placement import KeptAnswer, PlacementRecord
from engine.domain.conversation import MAX_HELD_LINES, HeldLine, ObjectiveAgenda
from engine.domain.traversal import TraversalId
from engine.domain.values import JsonValue
from engine.domain.visit import NodeVisit, VisitStatus

MESSAGES = Path(__file__).parents[2] / "config" / "conversation"
AGE = timedelta(hours=1)
AT = datetime(2026, 12, 28, tzinfo=UTC)
RUN = TraversalId(UUID(int=7))


def visit(
    seq: int,
    node: str,
    status: VisitStatus = VisitStatus.COMPLETED,
    *,
    node_type: str = "RESPOND",
    edge: str | None = "next",
    said: tuple[str, ...] = (),
    **result: JsonValue,
) -> NodeVisit:
    data: dict[str, JsonValue] = dict(result)
    if said:
        data["messages"] = [{"response_id": f"r{i}", "text": t} for i, t in enumerate(said)]
    return NodeVisit(
        traversal_id=RUN,
        visit_seq=seq,
        tenant_id="default",
        frame_depth=0,
        graph_id="toy",
        graph_version=1,
        node_id=node,
        node_type=node_type,
        status=status,
        edge_label=edge,
        to_node_id=None,
        result=data,
        started_at=AT,
        ended_at=AT,
    )


def asked(seq: int, node: str = "ask") -> NodeVisit:
    return visit(seq, node, VisitStatus.YIELDED, node_type="CONFIRM", edge=None, said=("Shall I?",))


def test_run_messages_are_keyed_as_the_runtime_keys_them_and_skip_questions() -> None:
    visits = [asked(2), visit(1, "tell", said=("One.", "Two.")), visit(4, "closed", said=("Bye.",))]
    found = run_messages(RUN, visits)
    assert [(m.delivery_key, m.text) for m in found] == [
        (f"{RUN}:1:0", "One."),
        (f"{RUN}:1:1", "Two."),
        (f"{RUN}:4:0", "Bye."),
    ]
    assert found[0].response_id == "r0"


def test_an_unseen_question_that_expired_quietly_is_seen_as_such() -> None:
    expired = visit(2, "ask", node_type="CONFIRM", edge=None, expired=True, resume_at="closed")
    closed = visit(3, "closed", said=("Closed for no reply.",))
    done = visit(4, "done", node_type="COMPLETE", edge=None, outcome="DONE")
    assert expired_unseen([asked(1), expired, closed, done])
    timeout_edge = visit(2, "ask", node_type="CONFIRM", edge="timeout")
    assert expired_unseen([asked(1), timeout_edge, done])
    failed = visit(2, "ask", VisitStatus.FAILED, edge=None, reason="PROMPT_EXPIRED")
    assert expired_unseen([asked(1), failed])


def test_a_run_that_said_wrote_or_asked_again_is_never_started_again() -> None:
    expired = visit(3, "ask", node_type="CONFIRM", edge=None, expired=True)
    said_first = [visit(1, "tell", said=("Hello.",)), asked(2), expired]
    assert not expired_unseen(said_first)
    answered = visit(2, "ask", node_type="CONFIRM", edge="yes")
    assert not expired_unseen([asked(1), answered])
    wrote_after = visit(3, "write", node_type="ACT")
    assert not expired_unseen(
        [asked(1), visit(2, "ask", node_type="CONFIRM", edge=None, expired=True), wrote_after]
    )
    asked_again = [asked(1), visit(2, "ask", node_type="CONFIRM", edge=None, expired=True)]
    assert not expired_unseen([*asked_again, asked(3, "again")])
    assert not expired_unseen([asked(1)])


def test_a_request_to_start_again_waits_first_in_the_queue() -> None:
    lane, queued = uuid4(), uuid4()
    agenda = ObjectiveAgenda(active=uuid4(), background=lane, queued=(queued,))
    moved = to_queue_front(agenda, lane)
    assert (moved.background, moved.queued) == (None, (lane, queued))
    assert to_queue_front(agenda, uuid4()) == agenda


def test_held_lines_are_added_once_and_bounded() -> None:
    def line(key: str) -> HeldLine:
        return HeldLine(objective=UUID(int=1), text=key, delivery_key=key)

    held = (line("a"),)
    assert [h.delivery_key for h in with_lines(held, [line("a"), line("b")])] == ["a", "b"]
    many = [line(str(i)) for i in range(MAX_HELD_LINES + 2)]
    assert len(with_lines((), many)) == MAX_HELD_LINES


def test_a_given_value_is_always_offered_keep_or_change() -> None:
    text = load_messages(MESSAGES, "en").model_copy(
        update={
            "given_confirm": "Earlier you told me {label}. Is it all right to use it here?",
            "placed_confirm": "Use {value}?",
        }
    )
    given = KeptAnswer(key="k", value="v", label="••v", origin="given", shown="••9")
    assert placed_confirm(text, given) == "Earlier you told me ••9. Is it all right to use it here?"
    assert placed_confirm(text, KeptAnswer(key="k", value="v", label="v")) is None
    free = KeptAnswer(key="k", value="v", label="v", free_text=True)
    assert placed_confirm(text, free) == "Use v?"
    record = PlacementRecord(trigger="start", graph="g", answers=[given, free])
    stored = placed_answers(
        record, text, now=datetime(2026, 12, 29, tzinfo=UTC), max_age=AGE, turn=None
    )
    assert [(a.key, a.given) for a in stored] == [("k", True), ("k", False)]
