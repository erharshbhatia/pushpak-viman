"""Code's checks on the placement reading's proposals: only a mapped
question, a quote found in the message, an offered option, or a text value found in the
message that fits the question's pattern is kept; the input shows no question on screen."""

import json
from dataclasses import dataclass, replace
from typing import Any, cast

import pytest

from engine.conversation.placement import (
    MapShape,
    Placement,
    ProposedAnswer,
    checked,
    render_input,
    shaped,
)
from engine.conversation.wake_context import ConversationValues
from engine.graph.analysis.question_map import MapOption, MapQuestion, WorkflowMap
from engine.graph.compiled import GraphRef

REF = GraphRef("w", 1)
WORKFLOW = WorkflowMap(
    root=REF,
    questions=(
        MapQuestion(
            key="w/kind",
            graph=REF,
            node_id="kind",
            node_type="CHOOSE",
            prompt="Which?",
            options=(MapOption("A", "First"), MapOption("B", "Second", leads_to="offer")),
        ),
        MapQuestion(
            key="w/num",
            graph=REF,
            node_id="num",
            node_type="COLLECT",
            prompt="Number?",
            slot_type="string",
            slot_pattern=r"\d{4}",
        ),
        MapQuestion(key="w/note", graph=REF, node_id="note", node_type="COLLECT", prompt="Note?"),
    ),
)
TEXT = "The  second one, number 1234, deliver near the PARK"


def proposals(*answers: tuple[str, str, str]) -> Placement:
    return Placement(answers=[ProposedAnswer(question=q, value=v, quote=s) for q, v, s in answers])


def test_checked_answers_are_kept_with_labels_and_free_text_marked() -> None:
    kept, dropped = checked(
        WORKFLOW,
        TEXT,
        proposals(
            ("w/kind", "B", "the second one"),
            ("w/num", "1234", "number 1234"),
            ("w/note", "near the park", "near the park"),
        ),
    )
    assert dropped == []
    assert [(a.key, a.value, a.label, a.free_text) for a in kept] == [
        ("w/kind", "B", "Second", False),
        ("w/num", "1234", "••••", False),
        ("w/note", "near the park", "••••park", True),
    ]


def test_anything_code_cannot_check_is_dropped_with_its_reason() -> None:
    kept, dropped = checked(
        WORKFLOW,
        TEXT,
        proposals(
            ("w/other", "x", "second"),
            ("w/kind", "C", "second"),
            ("w/kind", "A", "first one"),
            ("w/num", "9999", "number"),
            ("w/num", "number 1234", "number 1234"),
            ("w/note", "x", "near the park"),
        ),
        pending="w/note",
    )
    assert kept == []
    assert dropped == [
        "w/other:unmapped",
        "w/kind:option",
        "w/kind:quote",
        "w/num:value",
        "w/num:pattern",
        "w/note:pending",
    ]


def test_a_second_answer_for_one_question_is_dropped() -> None:
    kept, dropped = checked(
        WORKFLOW, TEXT, proposals(("w/kind", "B", "second"), ("w/kind", "A", "second"))
    )
    assert [a.value for a in kept] == ["B"]
    assert dropped == ["w/kind:duplicate"]


def test_the_input_leaves_out_the_question_on_screen() -> None:
    data = json.loads(render_input(WORKFLOW, "hi", "w/kind"))
    assert [q["key"] for q in data["questions"]] == ["w/num", "w/note"]
    assert data["question_on_screen"] == "w/kind"


def test_the_readings_meaning_is_sent_beside_the_message_with_its_rule() -> None:
    """The reading's plain-English meaning helps the placement reading
    understand a message in any language; without it the input and prompt are unchanged."""
    from engine.conversation.placement_prompt import MEANING_ADDITION, instructions_for

    data = json.loads(
        render_input(WORKFLOW, "server uthche na", None, meaning="the server does not start")
    )
    assert data["message"] == "server uthche na"
    assert data["meaning"] == "the server does not start"
    assert "meaning" not in json.loads(render_input(WORKFLOW, "hi", None))
    text, version = instructions_for(jumps=False, meaning=True)
    assert text.endswith(MEANING_ADDITION)
    assert version == "engine.placement@8+meaning1"


def test_a_menu_asked_before_comes_first_with_its_chosen_option_marked() -> None:
    """A jump is another option of a menu asked before, so the model sees which
    option was taken there."""
    data = json.loads(
        render_input(
            WORKFLOW, "hi", "w/num", asked_before=frozenset({"w/kind"}), chosen={"w/kind": "A"}
        )
    )
    first = data["questions"][0]
    assert first["key"] == "w/kind"
    assert first["asked_before"] is True
    assert [o.get("chosen", False) for o in first["options"]] == [True, False]
    assert "asked_before" not in data["questions"][1]


def _question(
    key: str, *, early: bool, reach: int, prompt: str = "A long question?"
) -> MapQuestion:
    return MapQuestion(
        key=key,
        graph=REF,
        node_id=key,
        node_type="CHOOSE",
        prompt=prompt,
        options=(MapOption("X", "Ex"),),
        early=early,
        reach=reach,
    )


def test_the_shaped_map_sends_early_questions_first_in_full_and_later_ones_in_brief() -> None:
    long = "a" * 50
    workflow = WorkflowMap(
        root=REF,
        questions=(
            _question("late_far", early=False, reach=9, prompt=long),
            _question("late_near", early=False, reach=2, prompt=long),
            _question("early", early=True, reach=5, prompt=long),
        ),
    )

    sent = shaped(workflow, MapShape(brief_prompt_chars=10, max_questions=2))

    assert [q.key for q in sent.questions] == ["early", "late_near"]
    assert sent.questions[0].prompt == long
    assert sent.questions[1].prompt == "a" * 10 + "…"
    assert sent.questions[1].options == (MapOption("X", "Ex"),)
    full = shaped(workflow, MapShape(brief=False, max_questions=3))
    assert all(q.prompt == long for q in full.questions)


def test_code_checks_against_the_shaped_map_so_an_unsent_question_is_never_kept() -> None:
    workflow = WorkflowMap(
        root=REF,
        questions=(_question("a", early=True, reach=0), _question("b", early=False, reach=1)),
    )
    sent = shaped(workflow, MapShape(max_questions=1))

    kept, dropped = checked(sent, "x", proposals(("b", "X", "x")))

    assert kept == []
    assert dropped == ["b:unmapped"]


class _Cases:
    def __init__(self) -> None:
        self.read = 0

    async def get(self, case_id: object) -> None:
        self.read += 1

    async def list_conversations(self, case_id: object, *, limit: int) -> list[object]:
        return []


@dataclass
class _Uow:
    cases: _Cases


@dataclass
class _Run:
    case_id: object = None
    origin_conversation_id: object = None


async def test_a_wake_reads_the_case_for_placed_answers() -> None:
    """Placed answers are always read on a wake."""
    uow = _Uow(_Cases())
    await ConversationValues().load(cast(Any, uow), cast(Any, _Run()), None)
    assert uow.cases.read == 1


def test_placement_prompts_are_versioned_with_the_request_rule() -> None:
    """Placement prompt versions: @8 (base) and @9 (jumps). The request's words may
    answer a later question with options (as @2 let them; dropping it left "where can i top up
    data centre" asking the visit reason again), never the value of a question without options."""
    from engine.conversation.placement_prompt import (
        INSTRUCTIONS,
        JUMP_ADDITION,
        JUMP_INSTRUCTIONS,
        instructions_for,
    )

    assert "Give request:" in INSTRUCTIONS
    assert "can also answer a later question with\n  options" in INSTRUCTIONS
    assert "never the value of a\n  question without options" in INSTRUCTIONS
    assert JUMP_INSTRUCTIONS == INSTRUCTIONS + JUMP_ADDITION
    assert instructions_for(jumps=True) == (JUMP_INSTRUCTIONS, "engine.placement@9")
    assert instructions_for(jumps=False) == (INSTRUCTIONS, "engine.placement@8")


def test_only_an_answer_quoting_part_of_the_message_is_placed_ahead() -> None:
    """`placement.ahead`: the rest of the message may answer later questions."""
    from engine.conversation.manager import answers_part
    from engine.conversation.reading import Answer, AnswerKind, Reading

    def reading(quote: str | None, whole: bool = False) -> Reading:
        answer = Answer(
            kind=AnswerKind.CHOICE, value="M", whole_message=whole, quote=quote, confidence=1.0
        )
        return Reading(answer=answer)

    text = "monthly, the latest one"
    assert answers_part(reading("monthly"), text)
    assert not answers_part(reading("Monthly,  the latest one"), text)
    assert not answers_part(reading("monthly", whole=True), text)
    assert not answers_part(reading(None), text)
    assert not answers_part(Reading(), text)


def test_options_of_a_menu_asked_before_show_the_question_they_lead_to_when_on() -> None:
    """`placement.option_paths`: only menus asked before, only when on; the
    prompt version is marked."""
    from engine.conversation.placement_prompt import PATHS_ADDITION, instructions_for

    workflow = replace(WORKFLOW, then=(("w/kind", "B", "Which one?"),))
    asked = frozenset({"w/kind"})

    def options(paths: bool, asked_before: frozenset[str]) -> list[dict[str, Any]]:
        data = json.loads(
            render_input(workflow, "hi", "w/num", asked_before=asked_before, paths=paths)
        )
        found = next(q for q in data["questions"] if q["key"] == "w/kind")
        return cast(list[dict[str, Any]], found["options"])

    assert [o.get("then_asks") for o in options(True, asked)] == [None, "Which one?"]
    assert all("then_asks" not in o for o in options(False, asked))
    assert all("then_asks" not in o for o in options(True, frozenset()))
    text, version = instructions_for(jumps=True, paths=True)
    assert text.endswith(PATHS_ADDITION)
    assert version == "engine.placement@9+paths1"
    assert instructions_for(jumps=False, paths=True)[1] == "engine.placement@8"


def test_under_the_cap_questions_with_options_come_before_detail_questions() -> None:
    """A cap filled by early detail questions (identifiers) must not drop a later
    menu that decides what the customer wants."""
    detail = [
        MapQuestion(
            key=f"w/d{i}",
            graph=REF,
            node_id=f"d{i}",
            node_type="COLLECT",
            prompt="Id?",
            early=True,
            reach=i,
        )
        for i in range(3)
    ]
    menu = _question("w/menu", early=False, reach=9)
    workflow = WorkflowMap(root=REF, questions=(*detail, menu))
    kept = shaped(workflow, MapShape(max_questions=2))
    assert [q.key for q in kept.questions] == ["w/menu", "w/d0"]


def test_one_quote_the_same_words_answer_only_the_nearest_menu() -> None:
    """`placement.one_quote`: an offer a later menu makes is never answered
    by the words that already chose the nearer menu; off, each proposal stands alone."""
    later = MapQuestion(
        key="w/offer",
        graph=REF,
        node_id="offer",
        node_type="CHOOSE",
        prompt="Instead?",
        options=(MapOption("X", "Other way"), MapOption("Y", "Same way")),
    )
    workflow = replace(WORKFLOW, questions=(*WORKFLOW.questions, later))
    placed = proposals(("w/offer", "Y", "the second one"), ("w/kind", "B", "second one"))
    kept, dropped = checked(workflow, TEXT, placed)
    assert [a.key for a in kept] == ["w/kind"]
    assert dropped == ["w/offer:same_words"]
    elsewhere = proposals(("w/offer", "Y", "deliver near the park"), ("w/kind", "B", "second"))
    assert len(checked(workflow, TEXT, elsewhere)[0]) == 2


REQUEST = "i want to visit the data centre because the front desk ignored me"


def _request(request: str, *answers: tuple[str, str, str]) -> Placement:
    return Placement(
        request=request,
        answers=[ProposedAnswer(question=q, value=v, quote=s) for q, v, s in answers],
    )


def test_a_free_text_value_from_the_request_words_is_dropped() -> None:
    """Equal to, inside, or containing the request words."""
    request = "i want to visit the data centre"
    for value in (request, "visit the data centre", REQUEST):
        kept, dropped = checked(
            WORKFLOW,
            REQUEST,
            _request(request, ("w/note", value, value)),
            trigger="start",
        )
        assert kept == []
        assert dropped == ["w/note:request_words"]


def test_a_free_text_detail_outside_the_request_is_kept_for_keep_or_change() -> None:
    detail = "the front desk ignored me"
    kept, dropped = checked(
        WORKFLOW,
        REQUEST,
        _request("i want to visit the data centre", ("w/note", detail, detail)),
        trigger="start",
    )
    assert dropped == []
    assert [(a.key, a.free_text) for a in kept] == [("w/note", True)]


def test_a_menu_option_and_a_patterned_value_may_come_from_the_request() -> None:
    text = "the second one with 1234 please"
    kept, dropped = checked(
        WORKFLOW,
        text,
        _request(text, ("w/kind", "B", "the second one"), ("w/num", "1234", "1234")),
        trigger="start",
    )
    assert dropped == []
    assert [a.key for a in kept] == ["w/kind", "w/num"]


def test_without_request_words_a_start_keeps_no_free_text_but_other_triggers_do() -> None:
    detail = "near the park"
    for request in ("", "words not in the message"):
        placement = _request(request, ("w/note", detail, detail), ("w/kind", "B", "second"))
        kept, dropped = checked(WORKFLOW, TEXT, placement, trigger="start")
        assert [a.key for a in kept] == ["w/kind"]
        assert dropped == ["w/note:request_unknown"]
        unfit = checked(WORKFLOW, TEXT, placement, trigger="unfit")[0]
        assert sorted(a.key for a in unfit) == ["w/kind", "w/note"]


def test_the_request_overlap_uses_normalised_text_in_any_script() -> None:
    bengali = "আমি  ডেটা সেন্টারে যেতে চাই"
    hindi = "मुझे डेटा सेंटर जाना है"
    for text in (bengali, hindi):
        kept, dropped = checked(
            WORKFLOW,
            text,
            _request(text.upper(), ("w/note", " ".join(text.split()), text)),
            trigger="start",
        )
        assert kept == []
        assert dropped == ["w/note:request_words"]


def _given_value(gid: str, value: str, *, source: str = "x/ask", pii: bool = True) -> Any:
    from engine.conversation.given_values import GivenValue, value_form
    from tests.persistence.contracts.builders import AT

    return GivenValue(
        id=gid,
        value=value,
        form=value_form(value),
        slot_type="string",
        source=source,
        asks="Which reference?",
        describe="the reference",
        pii=pii,
        observed_at=AT,
        traversal_id=REF_RUN,
        objective=REF_RUN,
    )


REF_RUN = __import__("uuid").UUID(int=7)
GIVEN_MAP = replace(
    WORKFLOW,
    questions=(
        *WORKFLOW.questions,
        MapQuestion(
            key="w/ref",
            graph=REF,
            node_id="ref",
            node_type="COLLECT",
            prompt="Reference?",
            slot_type="string",
            customer=True,
        ),
    ),
)


def _reuse(*items: tuple[str, str, str], other: bool = False) -> Placement:
    from engine.conversation.placement import ProposedReuse

    return Placement(
        reuse=[
            ProposedReuse(question=q, given=g, same=q != "none", quote=s, means_other=other)
            for q, g, s in items
        ]
    )


def test_a_fitting_given_value_is_kept_masked_with_its_origin() -> None:
    """Always keep-or-change; the label masks a personal value."""
    from engine.conversation.placement import checked_reuse

    given = [_given_value("g1", "07/52384/26")]
    kept, dropped = checked_reuse(
        GIVEN_MAP, "visit for this application", _reuse(("w/ref", "g1", "this application")), given
    )
    assert dropped == []
    [answer] = kept
    assert (answer.key, answer.value, answer.label) == ("w/ref", "07/52384/26", "••••4/26")
    assert (answer.origin, answer.referred, answer.given_from) == ("given", True, "x/ask")


def test_a_given_value_is_masked_for_logs_even_when_not_personal() -> None:
    """The label (logs, audit, traces, the lines model) is always masked; only
    the offer shows a value that is not personal in full."""
    from engine.conversation.placement import checked_reuse

    given = [
        _given_value("g1", "07/52384/26", pii=False),
        _given_value("g2", "02/22222/22", source="x/other"),
    ]
    kept, _ = checked_reuse(
        GIVEN_MAP, "visit for this application", _reuse(("w/ref", "g1", "")), given
    )
    [answer] = kept
    assert (answer.label, answer.shown) == ("••••4/26", "07/52384/26")
    kept, _ = checked_reuse(GIVEN_MAP, "x", _reuse(("w/ref", "g2", "")), given)
    [answer] = kept
    assert (answer.label, answer.shown) == ("••••2/22", "••••2/22")


def test_every_reuse_code_cannot_check_is_dropped_with_its_reason() -> None:
    from engine.conversation.placement import checked_reuse

    given = [_given_value("g1", "07/52384/26"), _given_value("g2", "1234", pii=False)]
    kept, dropped = checked_reuse(
        GIVEN_MAP,
        "visit please",
        _reuse(
            ("w/ref", "g9", ""),
            ("w/gone", "g1", ""),
            ("w/note", "g1", ""),
            ("w/num", "g1", ""),
            ("w/kind", "g1", ""),
            ("none", "g1", ""),
            ("w/ref", "g2", "words not said"),
            ("w/ref", "g1", ""),
        ),
        given,
        answered=frozenset({"w/num"}),
        pending="w/note",
    )
    assert [(a.value, a.referred) for a in kept] == [("1234", False)]
    assert dropped == [
        "w/ref:given.unknown",
        "w/gone:given.unmapped",
        "w/note:given.pending",
        "w/num:given.answered",
        "w/kind:given.fit",
        "w/ref:given.duplicate",
    ]
    other = checked_reuse(GIVEN_MAP, "x", _reuse(("w/ref", "g1", ""), other=True), given)
    assert other == ([], ["w/ref:given.other"])


def _same_slot() -> tuple[Any, Any]:
    """A question, and a value given in another workflow to one that saves under the same name
    with a looser pattern (as two workflows can ask for the same account)."""
    pattern = r"^[0-9]{8}$"
    asks = MapQuestion(
        key="w/cust",
        graph=WORKFLOW.root,
        node_id="cust",
        node_type="COLLECT",
        prompt="Number?",
        slot_type="string",
        slot_pattern=pattern,
        save_as="ctx.number",
        customer=True,
        reach=1,
    )
    given = replace(
        _given_value("g1", "11000001"), slot="ctx.number", pattern=r"^([0-9]+|[^@]+@[^@]+)$"
    )
    return replace(WORKFLOW, questions=(asks,)), given


@pytest.mark.parametrize("answered", [True, False])
def test_the_same_thing_asked_again_is_offered_whatever_the_model_says(answered: bool) -> None:
    """The model proposed nothing, or did not answer in time."""
    from engine.conversation.placement import checked_reuse

    workflow, given = _same_slot()
    placement = Placement() if answered else None
    kept, _ = checked_reuse(workflow, "আমার চালান দেখান", placement, [given])
    assert [(a.key, a.value, a.origin) for a in kept] == [("w/cust", "11000001", "given")]


def test_a_subgraph_asking_for_the_same_thing_under_its_own_name_is_offered_it_too() -> None:
    """The payment workflow passes its own question by and its lookup subgraph asks."""
    from engine.conversation.placement import checked_reuse

    workflow, given = _same_slot()
    first = workflow.questions[0]
    lookup = replace(first, key="look/id", node_id="id", save_as="ctx.id", reach=2)
    other = replace(lookup, key="look/ref", node_id="ref", slot_pattern=r"^[0-9]+$")
    both = replace(workflow, questions=(first, lookup, other))
    kept, _ = checked_reuse(both, "pay my invoice", None, [given])
    assert [a.key for a in kept] == ["w/cust", "look/id"]


@pytest.mark.parametrize("key", ["w/cust,", "w/cust,quote:", "w/kind,w/cust"])
def test_a_reuse_whose_key_has_something_stuck_to_it_is_kept(key: str) -> None:
    from engine.conversation.placement import checked_reuse

    workflow, given = _same_slot()
    elsewhere = replace(given, slot="ctx.reference")
    kept, _ = checked_reuse(workflow, "pay my invoice", _reuse((key, "g1", "")), [elsewhere])
    assert [a.key for a in kept] == ["w/cust"]


def test_the_same_thing_is_not_offered_against_the_message_or_a_refused_answer() -> None:
    from engine.conversation.placement import checked_reuse

    workflow, given = _same_slot()
    assert checked_reuse(workflow, "pay 22000002", None, [given]) == ([], [])
    other = _reuse(("w/cust", "g1", ""), other=True)
    assert checked_reuse(workflow, "my other one", other, [given])[0] == []
    unlike = replace(given, slot="ctx.reference")
    assert checked_reuse(workflow, "pay", None, [unlike]) == ([], [])
    free = replace(workflow.questions[0], slot_pattern=None)
    note = replace(given, pattern=None)
    assert checked_reuse(replace(workflow, questions=(free,)), "pay", None, [note]) == ([], [])
    again = replace(workflow.questions[0], key="w/again", node_id="again", reach=2)
    twice = replace(workflow, questions=(workflow.questions[0], again))
    assert [a.key for a in checked_reuse(twice, "pay", None, [given])[0]] == ["w/cust"]


@pytest.mark.parametrize(
    "text", ["pay 22000002.", "(22000002)", "for 22000002, please", "pay 2200 0002"]
)
def test_a_value_written_with_punctuation_or_spaces_still_counts_as_in_the_message(
    text: str,
) -> None:
    from engine.conversation.placement import checked_reuse

    workflow, given = _same_slot()
    assert checked_reuse(workflow, text, None, [given]) == ([], [])


def test_the_first_ask_is_told_within_its_own_graph() -> None:
    """Another graph of the workflow that saves under the same name, met earlier, does not
    make this graph's first question a second ask; nor does a second ask lend its pattern."""
    from engine.conversation.placement import checked_reuse

    workflow, given = _same_slot()
    first = replace(workflow.questions[0], reach=5)
    elsewhere = replace(first, key="pick/id", node_id="id", slot_pattern=r"^[0-9]{7,8}$", reach=1)
    kept, _ = checked_reuse(replace(workflow, questions=(elsewhere, first)), "pay", None, [given])
    assert sorted(a.key for a in kept) == ["pick/id", "w/cust"]

    lookup = replace(first, key="look/id", node_id="id", save_as="ctx.id", reach=6)
    again = replace(
        lookup, key="look/again", node_id="again", slot_pattern=r"^[0-9]{7,8}$", reach=7
    )
    other = replace(again, key="pick/other", node_id="other", save_as="ctx.other", reach=8)
    named = replace(given, slot="ctx.id")
    asked = replace(workflow, questions=(lookup, again, other))
    assert [a.key for a in checked_reuse(asked, "pay", None, [named])[0]] == ["look/id"]


def test_the_input_lists_given_values_by_shape_never_by_value() -> None:
    given = [_given_value("g1", "07/52384/26")]
    raw = render_input(GIVEN_MAP, "hi", None, given=given)
    assert "18609" not in raw
    data = json.loads(raw)
    assert data["given"] == [
        {
            "id": "g1",
            "asked_for": "Which reference?",
            "holds": "the reference",
            "type": "string",
            "form": "99/99999/99",
        }
    ]
    fits_on = {q["key"]: q.get("given_fits") for q in data["questions"]}
    assert fits_on == {"w/kind": None, "w/num": None, "w/note": None, "w/ref": ["g1"]}
    assert "given" not in json.loads(render_input(GIVEN_MAP, "hi", None))


def test_the_given_prompt_addition_is_marked_and_only_sent_with_given_values() -> None:
    from engine.conversation.placement_prompt import (
        GIVEN_ADDITION,
        INSTRUCTIONS,
        instructions_for,
    )

    assert instructions_for(jumps=False) == (INSTRUCTIONS, "engine.placement@8")
    text, version = instructions_for(jumps=False, given=True)
    assert text == INSTRUCTIONS + GIVEN_ADDITION
    assert version == "engine.placement@8+given1"
    assert instructions_for(jumps=True, paths=True, given=True)[1] == (
        "engine.placement@9+paths1+given1"
    )


def test_a_question_a_given_value_fits_is_kept_under_the_cap() -> None:
    workflow = WorkflowMap(
        root=REF,
        questions=(
            _question("a", early=True, reach=0),
            _question("b", early=True, reach=1),
            MapQuestion(key="w/ref", graph=REF, node_id="ref", node_type="COLLECT", prompt="?"),
        ),
    )
    assert [q.key for q in shaped(workflow, MapShape(max_questions=2)).questions] == ["a", "b"]
    kept = shaped(workflow, MapShape(max_questions=2), keep=frozenset({"w/ref"}))
    assert [q.key for q in kept.questions] == ["w/ref", "a"]
