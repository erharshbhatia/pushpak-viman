"""Placed answers: a question with no `when_known` uses an answer the
placement reading found for it once, checked by its own rules; a skip states the value; a
free-text question asks keep-or-change; a declared `when_known`, a filled slot, a later
attempt or a stale answer leave the question asked as usual."""

from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import pytest

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.placement import PlacedAnswer
from engine.domain.traversal import Frame
from engine.domain.turn import Turn, TurnId
from engine.nodes.choose import ChooseExecutor
from engine.nodes.collect import CollectExecutor
from engine.nodes.prefill import PLACED_CONFIRM_STATE, PLACED_RESPONSE
from engine.nodes.results import Follow, Yield
from tests.nodes.support import NOW, ROOT_HEADER, compile_graph, context, fact, turn

GRAPH = compile_graph(
    ROOT_HEADER
    + """
context:
  ref: {type: string, source: CUSTOMER}
  note: {type: string, source: CUSTOMER}
  hint: {type: string, source: CUSTOMER}
  period: {type: "enum[CURRENT, PREVIOUS]", source: CUSTOMER}
entry: ask_ref
nodes:
  ask_ref:
    type: COLLECT
    prompt: ask
    slot: {name: ref, type: string, pattern: "\\\\d{4}"}
    max_attempts: 2
    save_as: ctx.ref
    edges: {next: end, exhausted: end}
  ask_note:
    type: COLLECT
    prompt: ask
    slot: {name: note, type: string}
    max_attempts: 2
    save_as: ctx.note
    edges: {next: end, exhausted: end}
  pick_period:
    type: CHOOSE
    prompt: ask
    choices: [CURRENT, PREVIOUS]
    save_as: ctx.period
    edges: {choice.PREVIOUS: earlier, next: end}
  pick_listed:
    type: CHOOSE
    prompt: ask
    options: "(has(ctx.note) ? ['NOTE'] : []) + ['CURRENT']"
    option_id: item
    option_label: ask
    save_as: ctx.period
    edges: {next: end}
  declared:
    type: CHOOSE
    prompt: ask
    choices: [CURRENT, PREVIOUS]
    save_as: ctx.period
    when_known: {mode: skip}
    edges: {next: end}
  declared_note:
    type: COLLECT
    prompt: ask
    slot: {name: note, type: string}
    max_attempts: 2
    save_as: ctx.note
    when_known: {mode: confirm, confirm_prompt: ask}
    edges: {next: end, exhausted: end}
  declared_ref:
    type: COLLECT
    prompt: ask
    slot: {name: ref, type: string, pattern: "\\\\d{4}"}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: confirm, from: ctx.hint, confirm_prompt: ask}
    edges: {next: end, exhausted: end}
  own_ref:
    type: COLLECT
    prompt: ask
    slot: {name: ref, type: string, pattern: "\\\\d{4}"}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: confirm, confirm_prompt: ask}
    edges: {next: end, exhausted: end}
  ask_mail:
    type: COLLECT
    prompt: ask
    slot: {name: note, type: string, pattern: "[a-z.]+@[a-z.]+"}
    max_attempts: 2
    save_as: ctx.note
    edges: {next: end, exhausted: end}
  ask_checked:
    type: COLLECT
    prompt: ask
    slot: {name: note, type: string, pattern: "^(?:[0-9]+|[a-z.]+@[a-z.]+)$", validate: "value.matches('^[0-9]{4}$')"}
    max_attempts: 2
    save_as: ctx.note
    edges: {next: end, exhausted: end}
  ask_name:
    type: COLLECT
    prompt: ask
    slot: {name: note, type: string, pattern: "^[A-Za-z .]{2,40}$"}
    max_attempts: 2
    save_as: ctx.note
    edges: {next: end, exhausted: end}
  ask_small:
    type: COLLECT
    prompt: ask
    slot: {name: note, type: string, pattern: "^[0-9]{1,2}$"}
    max_attempts: 2
    save_as: ctx.note
    edges: {next: end, exhausted: end}
  ask_any:
    type: COLLECT
    prompt: ask
    slot: {name: note, type: string, pattern: "^.{3,40}$"}
    max_attempts: 2
    save_as: ctx.note
    edges: {next: end, exhausted: end}
  earlier: {type: COMPLETE, outcome: EARLIER}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which one?"}}}
"""
)


def placed(
    node: str, value: str, *, confirm: str | None = None, age_s: float = 3600
) -> dict[str, PlacedAnswer]:
    key = f"g/{node}"
    return {
        key: PlacedAnswer(
            key=key,
            value=value,
            observed_at=NOW - timedelta(minutes=1),
            max_age=timedelta(seconds=age_s),
            label=f"label of {value}",
            confirm=confirm,
        )
    }


async def test_a_placed_option_skips_the_choice_by_its_own_exit_silently() -> None:
    """The skip is recorded in the audit with the label, never said."""
    ctx = context(GRAPH, "pick_period", placed=placed("pick_period", "PREVIOUS"))
    result = await ChooseExecutor().execute(GRAPH.node("pick_period").spec, ctx)
    assert isinstance(result, Follow)
    assert result.label == "choice.PREVIOUS"
    saved = result.writes["ctx.period"]
    assert saved is not None
    assert saved.value == "PREVIOUS"
    assert saved.provenance.carried is not None
    assert saved.provenance.carried.origin is CarriedFrom.PLACEMENT
    assert saved.provenance.carried.used
    assert result.messages == ()
    prefilled = result.audit["prefilled"]
    assert isinstance(prefilled, dict)
    assert prefilled["outcome"] == "skipped"
    assert prefilled["label"] == "label of PREVIOUS"


async def test_a_placed_value_the_pattern_refuses_is_dropped_and_asked() -> None:
    ctx = context(GRAPH, "ask_ref", placed=placed("ask_ref", "12x"))
    result = await CollectExecutor().execute(GRAPH.node("ask_ref").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Which one?"
    prefilled = result.audit["prefilled"]
    assert isinstance(prefilled, dict)
    assert prefilled["outcome"] == "refused"


async def test_a_patterned_value_skips() -> None:
    ctx = context(GRAPH, "ask_ref", placed=placed("ask_ref", "1234"))
    result = await CollectExecutor().execute(GRAPH.node("ask_ref").spec, ctx)
    assert isinstance(result, Follow)
    assert result.label == "next"


async def test_free_text_asks_keep_or_change_then_keep_saves() -> None:
    answers = placed("ask_note", "near the park", confirm='You mentioned "near the park".')
    first = await CollectExecutor().execute(
        GRAPH.node("ask_note").spec, context(GRAPH, "ask_note", placed=answers)
    )
    assert isinstance(first, Yield)
    assert first.attempt is None
    assert first.question.prompt.response_id == PLACED_RESPONSE
    assert [o.id for o in first.question.options] == ["yes", "no"]
    kept = await CollectExecutor().execute(
        GRAPH.node("ask_note").spec,
        context(
            GRAPH,
            "ask_note",
            placed=answers,
            answer=turn(button="yes"),
            prompt_state=PLACED_CONFIRM_STATE,
        ),
    )
    assert isinstance(kept, Follow)
    assert not kept.messages
    saved = kept.writes["ctx.note"]
    assert saved is not None
    assert saved.value == "near the park"


async def test_free_text_change_asks_the_nodes_own_question() -> None:
    answers = placed("ask_note", "x", confirm="You mentioned x.")
    result = await CollectExecutor().execute(
        GRAPH.node("ask_note").spec,
        context(
            GRAPH,
            "ask_note",
            placed=answers,
            answer=turn(button="no"),
            prompt_state=PLACED_CONFIRM_STATE,
        ),
    )
    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Which one?"
    assert result.attempt == 1


async def test_nothing_is_used_when_the_slot_is_filled_the_node_asked_or_it_is_stale() -> None:
    spec = GRAPH.node("pick_period").spec
    answers = placed("pick_period", "PREVIOUS")
    filled = context(GRAPH, "pick_period", placed=answers, ctx={"period": fact("CURRENT")})
    asked = context(GRAPH, "pick_period", placed=answers, attempts={"pick_period": 1})
    stale = context(GRAPH, "pick_period", placed=placed("pick_period", "PREVIOUS", age_s=10))
    for ctx in (filled, asked, stale):
        result = await ChooseExecutor().execute(spec, ctx)
        assert isinstance(result, Yield)


async def test_a_declared_when_known_wins_over_a_placed_answer() -> None:
    ctx = context(GRAPH, "declared", placed=placed("declared", "PREVIOUS"))
    result = await ChooseExecutor().execute(GRAPH.node("declared").spec, ctx)
    assert isinstance(result, Yield)


async def test_a_question_with_when_known_but_nothing_carried_offers_a_placed_answer() -> None:
    """`when_known` wins only when a value was carried in; with none,
    a value given earlier is still offered keep-or-change, and keep saves it."""
    spec = GRAPH.node("declared_note").spec
    answers = placed("declared_note", "near the park", confirm="You mentioned it.")
    first = await CollectExecutor().execute(spec, context(GRAPH, "declared_note", placed=answers))
    assert isinstance(first, Yield)
    assert first.question.prompt.response_id == PLACED_RESPONSE
    kept = await CollectExecutor().execute(
        spec,
        context(
            GRAPH,
            "declared_note",
            placed=answers,
            answer=turn(button="yes"),
            prompt_state=PLACED_CONFIRM_STATE,
        ),
    )
    assert isinstance(kept, Follow)
    saved = kept.writes["ctx.note"]
    assert saved is not None
    assert saved.value == "near the park"


async def test_a_carried_value_the_question_refuses_still_leaves_the_placed_offer() -> None:
    """A start input that is no reference (a word the reading took for one) is
    dropped, and the reference given earlier is offered all the same."""
    carried = Fact(
        "mine",
        Provenance(
            source=FactSource.CUSTOMER,
            observed_at=NOW,
            carried=Carried(origin=CarriedFrom.READING, ref="t"),
        ),
    )
    ctx = context(
        GRAPH,
        "declared_ref",
        ctx={"hint": carried},
        placed=placed("declared_ref", "1234", confirm="You gave 1234 earlier."),
    )
    result = await CollectExecutor().execute(GRAPH.node("declared_ref").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.response_id == PLACED_RESPONSE
    marked = result.writes["ctx.hint"]
    assert marked is not None
    assert marked.provenance.carried is not None
    assert marked.provenance.carried.used


async def test_a_placed_answer_for_another_node_is_not_used() -> None:
    ctx = context(GRAPH, "pick_period", placed=placed("ask_ref", "PREVIOUS"))
    result = await ChooseExecutor().execute(GRAPH.node("pick_period").spec, ctx)
    assert isinstance(result, Yield)


async def test_an_empty_initial_value_does_not_block_a_placed_answer() -> None:
    ctx = context(
        GRAPH,
        "ask_ref",
        placed=placed("ask_ref", "1234"),
        ctx={"ref": fact("")},
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_ref").spec, ctx)
    assert isinstance(result, Follow)


async def test_a_jump_answer_replaces_the_choice_made_before_it_but_never_a_later_one() -> None:
    """The run was moved back to the menu for this answer."""
    spec = GRAPH.node("pick_period").spec
    jump = {k: replace(a, jump=True) for k, a in placed("pick_period", "PREVIOUS").items()}
    before = fact("CURRENT", at=NOW - timedelta(minutes=5))
    result = await ChooseExecutor().execute(
        spec, context(GRAPH, "pick_period", placed=jump, ctx={"period": before})
    )
    assert isinstance(result, Follow)
    assert result.label == "choice.PREVIOUS"
    later = context(GRAPH, "pick_period", placed=jump, ctx={"period": fact("CURRENT")})
    assert isinstance(await ChooseExecutor().execute(spec, later), Yield)


async def test_a_jump_answer_is_ordered_by_turn_not_by_clock() -> None:
    """Under one clock reading the held answer and the jump look simultaneous;
    the jump still replaces it while its own message is handled, once, and never later."""
    spec = GRAPH.node("pick_period").spec
    jump_turn = turn("previous one")
    jump = {
        k: replace(a, jump=True, observed_at=NOW, turn=str(jump_turn.id))
        for k, a in placed("pick_period", "PREVIOUS").items()
    }
    held = {"period": fact("CURRENT", at=NOW)}
    now_ctx = context(GRAPH, "pick_period", placed=jump, ctx=held, wake_turn=jump_turn)
    result = await ChooseExecutor().execute(spec, now_ctx)
    assert isinstance(result, Follow)
    assert result.label == "choice.PREVIOUS"
    saved = result.writes["ctx.period"]
    assert saved is not None
    used = {"period": saved}
    again = context(GRAPH, "pick_period", placed=jump, ctx=used, wake_turn=jump_turn)
    assert isinstance(await ChooseExecutor().execute(spec, again), Yield)
    later_turn = Turn(id=TurnId(UUID(int=100)), text="something else")
    later = context(GRAPH, "pick_period", placed=jump, ctx=held, wake_turn=later_turn)
    assert isinstance(await ChooseExecutor().execute(spec, later), Yield)


async def test_the_same_jump_asked_for_by_a_later_message_is_used_again() -> None:
    """The customer says the same thing again; the run moves back to the menu
    again and the new message's answer is used again (the menu is not asked), while a
    re-entry within that message finds it used."""
    spec = GRAPH.node("pick_period").spec
    first_turn = turn("previous one")
    first = {
        k: replace(a, jump=True, observed_at=NOW, turn=str(first_turn.id))
        for k, a in placed("pick_period", "PREVIOUS").items()
    }
    held = {"period": fact("CURRENT", at=NOW)}
    used = await ChooseExecutor().execute(
        spec, context(GRAPH, "pick_period", placed=first, ctx=held, wake_turn=first_turn)
    )
    assert isinstance(used, Follow)
    saved = used.writes["ctx.period"]
    assert saved is not None
    second_turn = Turn(id=TurnId(UUID(int=101)), text="previous one, I said")
    second = {k: replace(a, turn=str(second_turn.id)) for k, a in first.items()}
    again = context(
        GRAPH, "pick_period", placed=second, ctx={"period": saved}, wake_turn=second_turn
    )
    result = await ChooseExecutor().execute(spec, again)
    assert isinstance(result, Follow)
    assert result.label == "choice.PREVIOUS"
    resaved = result.writes["ctx.period"]
    assert resaved is not None
    reentry = context(
        GRAPH, "pick_period", placed=second, ctx={"period": resaved}, wake_turn=second_turn
    )
    assert isinstance(await ChooseExecutor().execute(spec, reentry), Yield)


async def test_a_listed_menu_takes_a_placed_option_only_when_the_run_offers_it() -> None:
    """Ids listable statically; the live options still decide."""
    spec = GRAPH.node("pick_listed").spec
    offered = context(GRAPH, "pick_listed", placed=placed("pick_listed", "CURRENT"))
    result = await ChooseExecutor().execute(spec, offered)
    assert isinstance(result, Follow)
    assert result.output == "CURRENT"
    absent = context(GRAPH, "pick_listed", placed=placed("pick_listed", "NOTE"))
    assert isinstance(await ChooseExecutor().execute(spec, absent), Yield)


@pytest.mark.parametrize("typed", ["1234", "9876"])
async def test_a_value_typed_at_the_offer_is_the_answer(typed: str) -> None:
    """ "Earlier you told me 1234. Is it all right to use it here?" answered with a reference."""
    ctx = context(
        GRAPH,
        "ask_ref",
        placed=placed("ask_ref", "1234", confirm="You gave 1234 earlier."),
        answer=turn(typed),
        prompt_state=PLACED_CONFIRM_STATE,
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_ref").spec, ctx)
    assert isinstance(result, Follow)
    saved = result.writes["ctx.ref"]
    assert saved is not None
    assert saved.value == typed


@pytest.mark.parametrize(
    ("typed", "outcome"), [("y.sharma@example.com", "changed"), ("n.roy@example.com", "kept")]
)
async def test_a_typed_value_whose_letters_hold_a_yes_or_no_word_is_still_the_value(
    typed: str, outcome: str
) -> None:
    offered = placed("ask_mail", "n.roy@example.com", confirm="You gave it earlier.")
    ctx = context(
        GRAPH, "ask_mail", placed=offered, answer=turn(typed), prompt_state=PLACED_CONFIRM_STATE
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_mail").spec, ctx)
    assert isinstance(result, Follow)
    assert result.output == typed
    prefilled = result.audit["prefilled"]
    assert isinstance(prefilled, dict)
    assert prefilled["outcome"] == outcome


@pytest.mark.parametrize(("typed", "kept"), [("ok", True), ("yes.", True), ("no", False)])
async def test_a_plain_yes_or_no_typed_at_the_offer_still_answers_it(
    typed: str, kept: bool
) -> None:
    offered = placed("ask_mail", "n.roy@example.com", confirm="You gave it earlier.")
    ctx = context(
        GRAPH, "ask_mail", placed=offered, answer=turn(typed), prompt_state=PLACED_CONFIRM_STATE
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_mail").spec, ctx)
    assert isinstance(result, Follow | Yield)
    assert isinstance(result, Follow) is kept
    prefilled = result.audit["prefilled"]
    assert isinstance(prefilled, dict)
    assert prefilled["outcome"] == ("kept" if kept else "changed")


@pytest.mark.parametrize("typed", ["123", "12345", "y.sharma@example.com", "n.roy@example.com"])
async def test_a_typed_value_the_questions_own_check_refuses_uses_an_attempt(typed: str) -> None:
    """The slot's form takes it, its `validate` does not: the node asks its own question as
    after any refused answer. The offer is not asked again and the offered value is not
    kept on the strength of a letter of the typed one."""
    offered = placed("ask_checked", "1234", confirm="You gave 1234 earlier.")
    ctx = context(
        GRAPH, "ask_checked", placed=offered, answer=turn(typed), prompt_state=PLACED_CONFIRM_STATE
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_checked").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.response_id != PLACED_RESPONSE
    assert result.question.attempt == 1
    assert result.state.get("placed") is not True
    prefilled = result.audit["prefilled"]
    assert isinstance(prefilled, dict)
    assert prefilled["outcome"] == "changed"


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("yes please", True),
        ("haan ji", True),
        ("no thanks", False),
        ("yes-please", True),
        ("ok.thanks", True),
        ("no - thanks", False),
        ("no/thanks", False),
    ],
)
async def test_plain_words_that_hold_a_yes_or_no_answer_the_offer(typed: str, kept: bool) -> None:
    """Also where the slot's own form would take those words (a name)."""
    offered = placed("ask_name", "Asha Roy", confirm="You gave Asha Roy earlier.")
    ctx = context(
        GRAPH, "ask_name", placed=offered, answer=turn(typed), prompt_state=PLACED_CONFIRM_STATE
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_name").spec, ctx)
    assert isinstance(result, Follow) is kept
    if isinstance(result, Follow):
        assert result.output == "Asha Roy"
    else:
        assert isinstance(result, Yield)
        assert result.question.prompt.response_id != PLACED_RESPONSE
        assert result.writes == {}


@pytest.mark.parametrize("typed", ["Y Ramesh", "Y. S. Reddy", "Han Li", "Ok Tedi", "Na Li"])
async def test_a_name_that_holds_a_yes_or_no_word_asks_the_offer_again(typed: str) -> None:
    """At a slot whose form takes plain words, such a reply may be the value or an answer to
    the offer: neither is taken (the offered value is not saved, the typed one is not
    either) and the offer is asked again, to be tapped."""
    offered = placed("ask_name", "Asha Roy", confirm="You gave Asha Roy earlier.")
    ctx = context(
        GRAPH, "ask_name", placed=offered, answer=turn(typed), prompt_state=PLACED_CONFIRM_STATE
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_name").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.response_id == PLACED_RESPONSE
    assert result.writes == {}


@pytest.mark.parametrize(
    ("node", "offered", "typed"),
    [("ask_small", "15", "1"), ("ask_any", "blue door", "ok :)"), ("ask_name", "Asha Roy", "Keep")],
)
async def test_an_answer_to_the_offer_that_also_fits_the_form_keeps_the_offered_value(
    node: str, offered: str, typed: str
) -> None:
    """An option's number, an option typed as shown and a yes with a symbol answer the
    offer even where the slot's own form would take them."""
    ctx = context(
        GRAPH,
        node,
        placed=placed(node, offered, confirm=f"You gave {offered} earlier."),
        answer=turn(typed),
        prompt_state=PLACED_CONFIRM_STATE,
    )
    result = await CollectExecutor().execute(GRAPH.node(node).spec, ctx)
    assert isinstance(result, Follow)
    assert result.output == offered


async def test_words_typed_at_the_offer_of_a_free_text_question_ask_it_again() -> None:
    """A slot with no pattern cannot tell a value from other words: nothing is saved."""
    ctx = context(
        GRAPH,
        "ask_note",
        placed=placed("ask_note", "ring twice", confirm="Use ring twice?"),
        answer=turn("near the park"),
        prompt_state=PLACED_CONFIRM_STATE,
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_note").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.response_id == PLACED_RESPONSE
    assert result.writes == {}


async def test_other_words_at_the_offer_ask_it_again() -> None:
    ctx = context(
        GRAPH,
        "ask_ref",
        placed=placed("ask_ref", "1234", confirm="You gave 1234 earlier."),
        answer=turn("what is that"),
        prompt_state=PLACED_CONFIRM_STATE,
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_ref").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.response_id == PLACED_RESPONSE


async def test_a_value_given_earlier_is_not_offered_once_the_run_holds_it() -> None:
    """A question reached after the run took the value asks for another one. The
    caller's frame holds it here; an answer placed from the message is not affected."""
    offer = placed("ask_ref", "1234", confirm="You gave 1234 earlier.")
    given = {key: replace(answer, given=True) for key, answer in offer.items()}
    spec = GRAPH.node("ask_ref").spec

    free = await CollectExecutor().execute(spec, context(GRAPH, "ask_ref", placed=given))
    assert isinstance(free, Yield)
    assert free.question.prompt.response_id == PLACED_RESPONSE

    caller = Frame(graph_id="caller", graph_version=1, cursor="call", ctx={"number": fact(1234)})
    held = await CollectExecutor().execute(
        spec, context(GRAPH, "ask_ref", placed=given, stack=(caller,))
    )
    assert isinstance(held, Yield)
    assert held.question.prompt.text == "Which one?"

    handed = await CollectExecutor().execute(
        spec, context(GRAPH, "ask_ref", inputs={"number": fact("1234")}, placed=given)
    )
    assert isinstance(handed, Yield)
    assert handed.question.prompt.text == "Which one?"

    passing = Frame(
        graph_id="caller", graph_version=1, cursor="call", inputs={"number": fact("1234")}
    )
    passed = await CollectExecutor().execute(
        spec, context(GRAPH, "ask_ref", placed=given, stack=(passing,))
    )
    assert isinstance(passed, Yield)
    assert passed.question.prompt.text == "Which one?"

    typed = await CollectExecutor().execute(
        spec, context(GRAPH, "ask_ref", placed=offer, stack=(caller,))
    )
    assert isinstance(typed, Yield)
    assert typed.question.prompt.response_id == PLACED_RESPONSE


async def test_a_value_only_handed_to_the_run_at_its_start_does_not_hide_the_offer() -> None:
    """A start input carried into another slot and not used yet: the run has not taken the
    value, so the one given earlier is still offered. Once a question has used it, it has."""
    offer = placed("ask_ref", "1234", confirm="You gave 1234 earlier.")
    given = {key: replace(answer, given=True) for key, answer in offer.items()}
    spec = GRAPH.node("ask_ref").spec

    def carried(*, used: bool) -> Fact:
        how = Carried(origin=CarriedFrom.CUSTOMER_CONFIRMATION, ref=None, used=used)
        return Fact("1234", Provenance(source=FactSource.CUSTOMER, observed_at=NOW, carried=how))

    handed = context(GRAPH, "ask_ref", ctx={"hint": carried(used=False)}, placed=given)
    offered = await CollectExecutor().execute(spec, handed)
    assert isinstance(offered, Yield)
    assert offered.question.prompt.response_id == PLACED_RESPONSE

    taken = context(GRAPH, "ask_ref", ctx={"hint": carried(used=True)}, placed=given)
    plain = await CollectExecutor().execute(spec, taken)
    assert isinstance(plain, Yield)
    assert plain.question.prompt.text == "Which one?"


def _read_as_reference(word: str) -> Fact:
    return Fact(
        word,
        Provenance(
            source=FactSource.CUSTOMER,
            observed_at=NOW,
            carried=Carried(origin=CarriedFrom.READING, ref="t"),
        ),
    )


async def test_a_refused_value_in_the_questions_own_slot_does_not_hide_the_placed_offer() -> None:
    """The default `when_known` source is the slot the question saves to."""
    ctx = context(
        GRAPH,
        "own_ref",
        ctx={"ref": _read_as_reference("mine")},
        placed=placed("own_ref", "1234", confirm="You gave 1234 earlier."),
    )
    result = await CollectExecutor().execute(GRAPH.node("own_ref").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.response_id == PLACED_RESPONSE
    assert result.writes == {"ctx.ref": None}


async def test_a_placed_answer_used_at_once_replaces_the_refused_value_in_its_own_slot() -> None:
    """The placed value is what the slot holds afterwards, not the cleared one."""
    ctx = context(
        GRAPH,
        "own_ref",
        ctx={"ref": _read_as_reference("mine")},
        placed=placed("own_ref", "1234"),
    )
    result = await CollectExecutor().execute(GRAPH.node("own_ref").spec, ctx)
    assert isinstance(result, Follow)
    saved = result.writes["ctx.ref"]
    assert saved is not None
    assert saved.value == "1234"
    assert "refused" in result.audit


async def test_a_refused_value_from_another_slot_leaves_an_answer_already_held_alone() -> None:
    """The slot the question saves to holds an answer: the placed value is not offered over
    it, and the plain question is asked."""
    ctx = context(
        GRAPH,
        "declared_ref",
        ctx={"hint": _read_as_reference("mine"), "ref": fact("5555", source=FactSource.CUSTOMER)},
        placed=placed("declared_ref", "1234", confirm="You gave 1234 earlier."),
    )
    result = await CollectExecutor().execute(GRAPH.node("declared_ref").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.response_id != PLACED_RESPONSE


async def test_a_placed_answer_used_at_once_still_drops_the_refused_value() -> None:
    ctx = context(
        GRAPH,
        "declared_ref",
        ctx={"hint": _read_as_reference("mine")},
        placed=placed("declared_ref", "1234"),
    )
    result = await CollectExecutor().execute(GRAPH.node("declared_ref").spec, ctx)
    assert isinstance(result, Follow)
    saved, marked = result.writes["ctx.ref"], result.writes["ctx.hint"]
    assert saved is not None
    assert saved.value == "1234"
    assert marked is not None
    assert marked.provenance.carried is not None
    assert marked.provenance.carried.used
    refused = result.audit["refused"]
    assert isinstance(refused, dict)
    assert refused["outcome"] == "refused"
