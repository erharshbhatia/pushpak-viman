"""Where a jump back to a menu lands: the menu itself while its frame is on the
stack, else the call of the subgraph that asked it; never a frame that is gone."""

from datetime import UTC, datetime
from uuid import uuid4

from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage
from engine.domain.traversal import Frame
from engine.domain.values import JsonValue
from engine.domain.visit import NodeVisit, VisitStatus
from engine.runtime.jumps import Landing, pending_question, previous_question, visited_menus

AT = datetime(2026, 12, 13, tzinfo=UTC)
RUN = uuid4()


def _visit(
    seq: int,
    depth: int,
    graph: str,
    node: str,
    status: VisitStatus = VisitStatus.COMPLETED,
    node_type: str = "SET",
    result: dict[str, JsonValue] | None = None,
) -> NodeVisit:
    return NodeVisit(
        traversal_id=RUN,
        visit_seq=seq,
        tenant_id="t",
        frame_depth=depth,
        graph_id=graph,
        graph_version=1,
        node_id=node,
        node_type=node_type,
        status=status,
        edge_label=None,
        to_node_id=None,
        result=result or {},
        started_at=AT,
        ended_at=AT,
    )


def _asked(seq: int, depth: int, graph: str, node: str) -> NodeVisit:
    question = NeedInput(
        node_id=node,
        node_type="CHOOSE",
        prompt=RenderedMessage(response_id="p", text="Which one?"),
        options=(ChoiceOption(id="A", label="A"), ChoiceOption(id="B", label="B")),
    )
    return _visit(
        seq,
        depth,
        graph,
        node,
        VisitStatus.YIELDED,
        "CHOOSE",
        {"question": question.model_dump(mode="json")},
    )


def _frame(graph: str, cursor: str) -> Frame:
    return Frame(graph_id=graph, graph_version=1, cursor=cursor)


def test_a_menu_whose_frame_is_on_the_stack_is_landed_on_with_its_choice() -> None:
    visits = [
        _asked(1, 0, "root", "menu"),
        _visit(2, 0, "root", "menu", node_type="CHOOSE", result={"output": "A"}),
        _visit(3, 0, "root", "call"),
        _asked(4, 1, "child", "ask"),
    ]
    frames = [_frame("root", "call"), _frame("child", "ask")]
    (menu,) = visited_menus(frames, visits)
    assert menu.key == "root/menu"
    assert menu.landing == Landing(depth=0, node_id="menu", fresh=frozenset({"menu", "call"}))
    assert menu.chosen == "A"


def test_a_menu_of_a_returned_subgraph_lands_on_its_call() -> None:
    visits = [
        _visit(1, 0, "root", "call"),
        _asked(2, 1, "child", "menu"),
        _visit(3, 1, "child", "menu", node_type="CHOOSE", result={"output": "B"}),
        _visit(4, 0, "root", "call"),
        _asked(5, 0, "root", "closing"),
    ]
    (menu,) = visited_menus([_frame("root", "closing")], visits)
    assert menu.landing == Landing(depth=0, node_id="call", fresh=frozenset({"call", "closing"}))


def test_the_question_on_screen_is_not_a_menu_to_jump_to() -> None:
    assert visited_menus([_frame("root", "menu")], [_asked(1, 0, "root", "menu")]) == ()


def test_at_a_write_gating_question_only_a_jump_is_kept() -> None:
    from engine.conversation.manager import jumps_only
    from engine.conversation.placement import KeptAnswer

    back = KeptAnswer(key="g/menu", value="INVOICE", label="Invoice")
    ahead = KeptAnswer(key="g/later", value="X", label="X")
    kept, dropped = jumps_only([back, ahead], frozenset({"g/menu"}))
    assert kept == [back]
    assert dropped == ["g/later:gated"]


def test_a_start_gives_way_to_a_jump_but_a_stop_never_does() -> None:
    """Only a plan starting another workflow tries a jump in the active run first;
    a stop (even one that starts something after), the engine's own question, or a person on
    the case never does."""
    from uuid import uuid4

    from engine.conversation.manager import tries_jump_first
    from engine.conversation.plan import Cancel, PauseAndStart, Reask, Start

    start, now = Start(intent="X"), PauseAndStart(intent="X")
    assert tries_jump_first(start, asking=False, with_person=False)
    assert tries_jump_first(now, asking=False, with_person=False)
    assert not tries_jump_first(start, asking=True, with_person=False)
    assert not tries_jump_first(now, asking=False, with_person=True)
    assert not tries_jump_first(
        Cancel(traversal_id=uuid4(), then=start), asking=False, with_person=False
    )
    assert not tries_jump_first(Cancel(traversal_id=uuid4()), asking=False, with_person=False)
    assert not tries_jump_first(Reask(), asking=False, with_person=False)


# --- going back to the previous question (`conversation.go_back`) ---------


def test_going_back_lands_on_the_question_asked_before_the_pending_one() -> None:
    visits = [
        _asked(1, 0, "root", "menu"),
        _visit(2, 0, "root", "menu", node_type="CHOOSE", result={"output": "A"}),
        _asked(3, 0, "root", "confirm"),
        _visit(4, 0, "root", "confirm", node_type="CONFIRM"),
        _asked(5, 0, "root", "consent"),
    ]
    back = previous_question([_frame("root", "consent")], visits)
    assert back is not None
    assert back.landing == Landing(
        depth=0, node_id="confirm", fresh=frozenset({"confirm", "consent"})
    )


def test_going_back_never_passes_a_completed_write() -> None:
    visits = [
        _asked(1, 0, "root", "menu"),
        _visit(2, 0, "root", "menu", node_type="CHOOSE", result={"output": "A"}),
        _visit(3, 0, "root", "send", node_type="ACT"),
        _asked(4, 0, "root", "code"),
    ]
    assert previous_question([_frame("root", "code")], visits) is None


def test_going_back_with_no_earlier_question_finds_none() -> None:
    visits = [_visit(1, 0, "root", "start"), _asked(2, 0, "root", "menu")]
    assert previous_question([_frame("root", "menu")], visits) is None
    retried = [_asked(1, 0, "root", "menu"), _asked(2, 0, "root", "menu")]
    assert previous_question([_frame("root", "menu")], retried) is None


# --- the pending question asked afresh ------------------


def test_the_pending_question_is_landed_on_afresh_in_its_own_frame() -> None:
    """A value given earlier is offered at the question the run waits at: the run moves back
    into that question itself, so its count of attempts starts again and it asks first."""
    visits = [
        _visit(1, 0, "root", "call"),
        _asked(2, 1, "child", "ask"),
        _asked(3, 1, "child", "ask"),
    ]
    pending = pending_question([_frame("root", "call"), _frame("child", "ask")], visits)
    assert pending is not None
    assert pending.key == "child/ask"
    assert pending.landing == Landing(depth=1, node_id="ask", fresh=frozenset({"ask"}))


def test_no_pending_question_when_the_run_is_not_asking() -> None:
    frames = [_frame("root", "work")]
    assert pending_question(frames, []) is None
    assert pending_question(frames, [_visit(1, 0, "root", "work")]) is None
    # The question's frame is gone (the run moved on without asking again).
    assert pending_question(frames, [_asked(1, 1, "child", "ask")]) is None
