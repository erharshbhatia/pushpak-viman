"""Values the customer gave earlier in the conversation: what is remembered from
the visit log, the account rule, and how a value fits a later question (pure)."""

from datetime import timedelta
from typing import Any
from uuid import UUID

from engine.conversation.given_values import (
    GivenValue,
    RunScope,
    fits,
    fitting,
    remembered,
    value_form,
)
from engine.domain.conversation import ConfirmedCustomer
from engine.domain.visit import NodeVisit, VisitStatus
from engine.graph.analysis.question_map import MapOption, MapQuestion, WorkflowMap
from engine.graph.compiled import GraphRef
from tests.persistence.contracts.builders import AT

REF = GraphRef("w", 1)
RUN = UUID(int=1)
CASE = UUID(int=11)


def _question(node: str, slot: str, **extra: Any) -> MapQuestion:
    return MapQuestion(
        key=f"w/{node}",
        graph=REF,
        node_id=node,
        node_type=extra.pop("node_type", "COLLECT"),
        prompt=f"{node}?",
        slot_type=extra.pop("slot_type", "string"),
        save_as=f"ctx.{slot}",
        customer=extra.pop("customer", True),
        **extra,
    )


MAP = WorkflowMap(
    root=REF,
    questions=(
        _question("ask_ref", "ref", pii=True, describe="the reference"),
        _question("ask_note", "note"),
        _question("ask_code", "code"),
        _question("ask_internal", "internal", customer=False),
        _question(
            "pick_kind",
            "kind",
            node_type="CHOOSE",
            slot_type=None,
            options=(MapOption("NEW", "New one"), MapOption("OLD", "Old one")),
            branch=True,
        ),
        _question(
            "pick_more",
            "more",
            node_type="CHOOSE",
            slot_type=None,
            options=(MapOption("A", "A"),),
        ),
    ),
    values=(
        MapQuestion(
            key="w/read#mobile",
            graph=REF,
            node_id="read",
            node_type="SET",
            prompt="read",
            slot_type="string",
            slot_pattern=r"\d{10}",
            save_as="ctx.mobile",
            slot="mobile",
            pii=True,
        ),
    ),
)


def visit(
    seq: int, node: str, writes: dict[str, Any], *, run: UUID = RUN, node_type: str = "COLLECT"
) -> NodeVisit:
    at = AT + timedelta(seconds=seq)
    return NodeVisit(
        traversal_id=run,
        visit_seq=seq,
        tenant_id="t",
        frame_depth=0,
        graph_id="w",
        graph_version=1,
        node_id=node,
        node_type=node_type,
        status=VisitStatus.COMPLETED,
        edge_label="next",
        to_node_id="x",
        result={"writes": writes},
        started_at=at,
        ended_at=at,
    )


def runs(account: str | None = None) -> dict[UUID, RunScope]:
    return {RUN: RunScope(traversal_id=RUN, objective=CASE, root="w@1", account=account)}


def recall(
    visits: list[NodeVisit],
    *,
    account: str | None = None,
    confirmed: ConfirmedCustomer | None = None,
    limit: int = 8,
) -> tuple[GivenValue, ...]:
    return remembered(
        visits,
        runs(account),
        lambda ref: MAP if ref == "w@1" else None,
        confirmed=confirmed,
        limit=limit,
    )


def test_a_customer_answer_is_remembered_newest_first_with_its_form_and_source() -> None:
    found = recall(
        [
            visit(1, "ask_ref", {"ctx.ref": "07/52384/26"}),
            visit(2, "ask_note", {"ctx.note": "D-55"}),
            visit(3, "read", {"ctx.mobile": "5550000001", "ctx.other": "x"}, node_type="SET"),
        ]
    )
    assert [(g.id, g.source, g.value) for g in found] == [
        ("g1", "w/read#mobile", "5550000001"),
        ("g2", "w/ask_note", "D-55"),
        ("g3", "w/ask_ref", "07/52384/26"),
    ]
    assert found[2].form == "99/99999/99"
    assert found[2].describe == "the reference"
    assert found[2].label == "••••4/26"
    assert found[2].shown == "••••4/26"
    assert (found[1].label, found[1].shown) == ("••••", "D-55")


def test_a_value_that_is_not_personal_is_masked_everywhere_but_its_offer() -> None:
    """What logs, the audit, traces and models see is always masked."""
    [found] = recall([visit(1, "ask_note", {"ctx.note": "DKT-55821"})])
    assert found.label == "••••5821"
    assert found.shown == "DKT-55821"


def test_not_remembered_unmapped_non_customer_excluded_long_or_non_branch_menus() -> None:
    found = recall(
        [
            visit(1, "ask_internal", {"ctx.internal": "x1"}),
            visit(2, "ask_note", {"ctx.note": "please call me back after five"}),
            visit(3, "ask_otp", {"ctx.otp": "123456"}),
            visit(4, "pick_more", {"ctx.more": "A"}, node_type="CHOOSE"),
            visit(5, "unknown", {"ctx.ref": "07/52384/26"}),
            visit(6, "ask_code", {"ctx.code": True}),
        ]
    )
    assert found == ()


def test_a_menu_answer_is_not_remembered() -> None:
    assert recall([visit(1, "pick_kind", {"ctx.kind": "NEW"}, node_type="CHOOSE")]) == ()


def test_a_later_overwrite_or_clear_supersedes_and_duplicates_keep_the_newest() -> None:
    found = recall(
        [
            visit(1, "ask_ref", {"ctx.ref": "01/11111/11"}),
            visit(2, "ask_ref", {"ctx.ref": "01/22222/22"}),
            visit(3, "ask_note", {"ctx.note": "x9"}),
            visit(4, "clear", {"ctx.note": ""}, node_type="SET"),
            visit(5, "ask_code", {"ctx.code": "01/22222/22"}),
        ]
    )
    assert [(g.source, g.value) for g in found] == [("w/ask_code", "01/22222/22")]


def test_a_later_workflow_write_does_not_supersede_the_customer_answer() -> None:
    """An assignment of the workflow's own (not a customer's
    answer) at the slot the customer answered keeps the customer's value offerable; a clear
    by the workflow still forgets it."""
    found = recall(
        [
            visit(1, "ask_ref", {"ctx.ref": "01/11111/11"}),
            visit(2, "normalise", {"ctx.ref": "1111111"}, node_type="SET"),
        ]
    )
    assert [(g.source, g.value) for g in found] == [("w/ask_ref", "01/11111/11")]
    cleared = recall(
        [
            visit(1, "ask_ref", {"ctx.ref": "01/11111/11"}),
            visit(2, "normalise", {"ctx.ref": "1111111"}, node_type="SET"),
            visit(3, "reset", {"ctx.ref": ""}, node_type="SET"),
        ]
    )
    assert cleared == ()


def test_at_most_the_limit_newest_first() -> None:
    found = recall(
        [visit(i, "ask_ref" if i % 2 else "ask_note", {}) for i in range(1, 3)]
        + [visit(10 + i, f"n{i}", {}) for i in range(3)]
        + [
            visit(20, "ask_ref", {"ctx.ref": "a1"}),
            visit(21, "ask_note", {"ctx.note": "b2"}),
            visit(22, "ask_code", {"ctx.code": "c3"}),
        ],
        limit=2,
    )
    assert [g.value for g in found] == ["c3", "b2"]


def test_the_account_rule() -> None:
    """Account A's values never reach account B."""
    given = [visit(5, "ask_ref", {"ctx.ref": "a1"})]
    later = AT + timedelta(seconds=10)
    b_later = ConfirmedCustomer(ref="acct:B", confirmed_at=later)
    b_earlier = ConfirmedCustomer(ref="acct:B", confirmed_at=AT)
    assert recall(given, account="acct:A", confirmed=b_earlier) == ()
    assert recall(given, account="acct:A", confirmed=None) == ()
    assert len(recall(given, account="acct:B", confirmed=b_later)) == 1
    assert recall(given, confirmed=b_later) == ()
    assert len(recall(given, confirmed=b_earlier)) == 1
    assert len(recall(given, confirmed=None)) == 1


def test_value_form_keeps_shape_not_characters_in_any_script() -> None:
    assert value_form("07/52384/26") == "99/99999/99"
    assert value_form("০১/১৮৬০৯/১১") == "99/99999/99"
    assert value_form("०१-अब") == "99-AA"


def _given(value: str, **extra: Any) -> GivenValue:
    return GivenValue(
        id="g1",
        value=value,
        form=value_form(value),
        slot_type=extra.pop("slot_type", "string"),
        source=extra.pop("source", "v/ask"),
        asks="?",
        observed_at=AT,
        traversal_id=RUN,
        objective=CASE,
        **extra,
    )


def test_a_value_fits_a_question_without_options_of_its_type_and_pattern() -> None:
    plain = _question("ask_ref", "ref")
    patterned = _question("ask_num", "num", slot_pattern=r"\d{10}")
    menu = MAP.questions[4]
    assert fits(_given("07/52384/26"), plain)
    assert fits(_given("55500 00001"), patterned)
    assert not fits(_given("98000x00001"), patterned)
    assert not fits(_given("12", slot_type="int"), plain)
    assert not fits(_given("07/52384/26"), menu)
    assert not fits(_given("x", source="w/ask_ref"), _question("q", "q", customer=False))


def test_fitting_lists_the_questions_a_value_fits() -> None:
    kept, targets = fitting(MAP, [_given("07/52384/26")])
    assert len(kept) == 1
    assert targets == frozenset({"w/ask_ref", "w/ask_note", "w/ask_code"})
    assert fitting(MAP, [_given("12", slot_type="int")]) == ((), frozenset())
