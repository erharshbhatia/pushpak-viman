"""`when_known` on COLLECT and CHOOSE: a carried value skips or confirms the
question once; anything doubtful asks as usual."""

from collections.abc import Mapping
from datetime import timedelta
from decimal import Decimal
from typing import Any

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource, Provenance
from engine.domain.traversal import SubgraphReturn
from engine.domain.values import JsonValue
from engine.expr.unknown import Value
from engine.graph.compiled import CompiledGraph
from engine.nodes.choose import ChooseExecutor
from engine.nodes.collect import CollectExecutor
from engine.nodes.prefill import CONFIRM_STATE
from engine.nodes.results import Enter, Follow, NodeResult, Yield
from engine.nodes.subgraph import SubgraphExecutor
from tests.nodes.support import NOW, ROOT_HEADER, compile_graph, context, turn

GRAPH = compile_graph(
    ROOT_HEADER
    + """
context:
  ref: {type: string, source: CUSTOMER, freshness: 1h}
  qty: {type: int, source: CUSTOMER}
  period: {type: "enum[CURRENT, PREVIOUS]", source: CUSTOMER}
  codes: {type: "list<string>", source: COMPUTED}
  code: {type: string, source: CUSTOMER}
entry: ask_ref
nodes:
  ask_ref:
    type: COLLECT
    prompt: ask_ref
    slot: {name: ref, type: string, validate: "value.startsWith('C-')"}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: skip}
    edges: {next: end, exhausted: end}
  confirm_ref:
    type: COLLECT
    prompt: ask_ref
    slot: {name: ref, type: string}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: confirm, confirm_prompt: keep_ref}
    edges: {next: end, exhausted: end}
  copy_code:
    type: COLLECT
    prompt: ask_ref
    slot: {name: ref, type: string}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: confirm, from: ctx.code, confirm_prompt: keep_ref}
    edges: {next: end, exhausted: end}
  ask_account:
    type: COLLECT
    prompt: ask_ref
    slot: {name: ref, type: string, extract: auto, pattern: "\\\\d{8}"}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: skip}
    edges: {next: end, exhausted: end}
  copy_account:
    type: COLLECT
    prompt: ask_ref
    slot: {name: ref, type: string, pattern: "\\\\d{8}"}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: confirm, from: ctx.code, confirm_prompt: keep_ref}
    edges: {next: end, exhausted: end}
  ask_qty:
    type: COLLECT
    prompt: ask_ref
    slot: {name: qty, type: int}
    max_attempts: 2
    save_as: ctx.qty
    when_known: {mode: skip}
    edges: {next: end, exhausted: end}
  pick_period:
    type: CHOOSE
    prompt: ask_ref
    choices: [CURRENT, PREVIOUS]
    save_as: ctx.period
    when_known: {mode: skip}
    edges: {choice.PREVIOUS: earlier, next: end}
  confirm_period:
    type: CHOOSE
    prompt: ask_ref
    choices: [CURRENT, PREVIOUS]
    save_as: ctx.period
    when_known: {mode: confirm, confirm_prompt: keep_period}
    edges: {next: end}
  pick_code:
    type: CHOOSE
    prompt: ask_ref
    options: ctx.codes
    option_id: "item"
    option_label: code_label
    save_as: ctx.code
    when_known: {mode: skip}
    edges: {next: end}
  earlier: {type: COMPLETE, outcome: EARLIER}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask_ref: {mode: TEMPLATE, text: {en: {default: "Which one?"}}}
  keep_ref: {mode: TEMPLATE, text: {en: {default: "Keep {{ ctx.ref }}?"}}}
  keep_period: {mode: TEMPLATE, text: {en: {default: "Keep {{ ctx.period }}?"}}}
  code_label: {mode: TEMPLATE, text: {en: {default: "{{ item }}"}}}
"""
)
READING = Carried(origin=CarriedFrom.READING, ref="turn-1")


def carried(
    value: Value,
    *,
    used: bool = False,
    age: timedelta = timedelta(0),
    max_age: timedelta | None = timedelta(hours=1),
) -> Fact:
    provenance = Provenance(
        source=FactSource.CUSTOMER,
        observed_at=NOW - age,
        max_age=max_age,
        carried=Carried(origin=CarriedFrom.READING, ref="turn-1", used=used),
    )
    return Fact(value, provenance)


async def collect(node: str, graph: CompiledGraph = GRAPH, **kw: Any) -> NodeResult:
    return await CollectExecutor().execute(graph.node(node).spec, context(graph, node, **kw))


async def choose(node: str, **kw: Any) -> NodeResult:
    return await ChooseExecutor().execute(GRAPH.node(node).spec, context(GRAPH, node, **kw))


def _outcome(audit: Mapping[str, JsonValue]) -> JsonValue:
    prefilled = audit["prefilled"]
    assert isinstance(prefilled, dict)
    return prefilled["outcome"]


def _used(result: NodeResult, path: str) -> Fact:
    assert isinstance(result, Follow), result
    written = result.writes[path]
    assert written is not None
    assert written.provenance.carried is not None
    assert written.provenance.carried.used
    return written


async def test_skip_saves_the_carried_value_marked_used_without_asking() -> None:
    result = await collect("ask_ref", ctx={"ref": carried("C-1")})

    written = _used(result, "ctx.ref")
    assert isinstance(result, Follow)
    assert (result.label, result.output, written.value) == ("next", "C-1", "C-1")
    assert written.provenance.source is FactSource.CUSTOMER
    assert result.audit == {
        "prefilled": {
            "mode": "skip",
            "slot": "ref",
            "origin": "READING",
            "ref": "turn-1",
            "outcome": "skipped",
        }
    }


async def test_a_carried_value_is_converted_to_the_slot_type() -> None:
    result = await collect("ask_qty", ctx={"qty": carried("3")})

    assert _used(result, "ctx.qty").value == 3


async def test_a_carried_value_is_read_as_the_same_typed_text_would_be() -> None:
    """Trimmed, numbers as plain digits: the carried value meets the typed-answer path."""
    padded = await collect("ask_qty", ctx={"qty": carried("  3 ")})
    number = await collect("ask_qty", ctx={"qty": carried(Decimal("3"))})
    digits = await collect("ask_account", ctx={"ref": carried(Decimal("1.2345678E+7"))})

    assert _used(padded, "ctx.qty").value == 3
    assert _used(number, "ctx.qty").value == 3
    assert _used(digits, "ctx.ref").value == "12345678"


async def test_anything_doubtful_asks_as_usual() -> None:
    plain = Fact("C-1", Provenance(source=FactSource.CUSTOMER, observed_at=NOW))
    cases: dict[str, dict[str, Any]] = {
        "not carried": {"ctx": {"ref": plain}},
        "already used": {"ctx": {"ref": carried("C-1", used=True)}},
        "fails validate": {"ctx": {"ref": carried("X-1")}},
        "stale": {"ctx": {"ref": carried("C-1", age=timedelta(hours=2))}},
        "re-entry": {"ctx": {"ref": carried("C-1")}, "attempts": {"ask_ref": 1}},
    }
    for case, kw in cases.items():
        result = await collect("ask_ref", **kw)
        assert isinstance(result, Yield), case
        assert result.question.prompt.text == "Which one?", case
    misfit = await collect("ask_qty", ctx={"qty": carried("three")})
    assert isinstance(misfit, Yield)
    assert misfit.attempt == 1


async def test_a_carried_value_passes_the_slot_pattern_as_a_typed_answer_would() -> None:
    """The pattern applies, with the extractor's separator rule."""
    spaced = await collect("ask_account", ctx={"ref": carried("1234 5678")})
    within = await collect("ask_account", ctx={"ref": carried("account 12345678")})

    assert _used(spaced, "ctx.ref").value == "12345678"
    assert _used(within, "ctx.ref").value == "12345678"


async def test_a_carried_value_that_fails_the_pattern_is_dropped_and_the_question_asked() -> None:
    result = await collect("ask_account", ctx={"ref": carried("acct:1234")})

    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Which one?"
    assert result.attempt == 1
    assert result.writes == {"ctx.ref": None}
    assert _outcome(result.audit) == "refused"


async def test_a_refused_separate_source_is_marked_used_and_the_question_asked() -> None:
    result = await collect("copy_account", ctx={"code": carried("12-34")})

    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Which one?"
    dropped = result.writes["ctx.code"]
    assert dropped is not None
    assert dropped.provenance.carried is not None
    assert dropped.provenance.carried.used
    assert "ctx.ref" not in result.writes


async def test_a_value_that_fails_validate_is_dropped_too() -> None:
    result = await collect("ask_ref", ctx={"ref": carried("X-1")})

    assert isinstance(result, Yield)
    assert result.writes == {"ctx.ref": None}
    assert _outcome(result.audit) == "refused"


async def test_confirm_asks_keep_or_change_and_it_is_not_an_attempt() -> None:
    result = await collect("confirm_ref", ctx={"ref": carried("C-1")})

    assert isinstance(result, Yield)
    assert result.attempt is None
    assert result.question.prompt.text == "Keep C-1?"
    assert [o.id for o in result.question.options] == ["keep", "change"]
    assert dict(result.state) == CONFIRM_STATE


async def test_keep_saves_the_value_and_yes_counts_as_keep() -> None:
    for answer in (turn(button="keep"), turn("yes please")):
        result = await collect(
            "confirm_ref", ctx={"ref": carried("C-1")}, answer=answer, prompt_state=CONFIRM_STATE
        )
        assert _used(result, "ctx.ref").value == "C-1"
        assert isinstance(result, Follow)
        assert _outcome(result.audit) == "kept"


async def test_change_asks_the_node_question_as_its_first_attempt() -> None:
    result = await collect(
        "confirm_ref", ctx={"ref": carried("C-1")}, answer=turn("2"), prompt_state=CONFIRM_STATE
    )

    assert isinstance(result, Yield)
    assert (result.question.prompt.text, result.attempt) == ("Which one?", 1)
    assert _outcome(result.audit) == "changed"
    assert result.writes == {"ctx.ref": None}  # the rejected value is not left as the answer


async def test_a_separate_ctx_source_is_marked_used_on_keep_and_on_change() -> None:
    ctx = {"code": carried("C-7")}
    kept = await collect(
        "copy_code", ctx=ctx, answer=turn(button="keep"), prompt_state=CONFIRM_STATE
    )
    changed = await collect(
        "copy_code", ctx=ctx, answer=turn(button="change"), prompt_state=CONFIRM_STATE
    )

    assert _used(kept, "ctx.ref").value == "C-7"
    assert _used(kept, "ctx.code").value == "C-7"
    assert isinstance(changed, Yield)
    written = changed.writes["ctx.code"]
    assert written is not None
    assert written.provenance.carried is not None
    assert written.provenance.carried.used
    assert "ctx.ref" not in changed.writes


async def test_a_used_separate_source_is_not_offered_again() -> None:
    plain = Fact("X", Provenance(source=FactSource.CUSTOMER, observed_at=NOW))
    result = await collect("copy_code", ctx={"code": carried("C-7", used=True), "ref": plain})

    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Which one?"


async def test_an_unclear_answer_asks_keep_or_change_again() -> None:
    result = await collect(
        "confirm_ref", ctx={"ref": carried("C-1")}, answer=turn("hmm"), prompt_state=CONFIRM_STATE
    )

    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Keep C-1?"
    assert result.attempt is None


async def test_keep_of_a_value_that_went_stale_asks_the_node_question() -> None:
    stale = carried("C-1", age=timedelta(hours=2))
    result = await collect(
        "confirm_ref", ctx={"ref": stale}, answer=turn(button="keep"), prompt_state=CONFIRM_STATE
    )

    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Which one?"
    assert _outcome(result.audit) == "lapsed"


async def test_choose_skip_follows_the_answer_own_exit() -> None:
    result = await choose("pick_period", ctx={"period": carried("PREVIOUS", max_age=None)})

    written = _used(result, "ctx.period")
    assert isinstance(result, Follow)
    assert (result.label, written.value) == ("choice.PREVIOUS", "PREVIOUS")


async def test_choose_asks_when_the_value_is_not_an_option() -> None:
    result = await choose("pick_period", ctx={"period": carried("LAST_YEAR", max_age=None)})

    assert isinstance(result, Yield)
    assert [o.id for o in result.question.options] == ["CURRENT", "PREVIOUS"]
    assert result.writes == {"ctx.period": None}
    assert _outcome(result.audit) == "refused"


async def test_choose_from_data_saves_the_option_the_value_names() -> None:
    codes = Fact(["A", "B"], Provenance(source=FactSource.COMPUTED, observed_at=NOW))
    result = await choose("pick_code", ctx={"codes": codes, "code": carried("B")})

    assert _used(result, "ctx.code").value == "B"


async def test_choose_confirm_keep_and_change() -> None:
    ctx = {"period": carried("CURRENT", max_age=None)}
    first = await choose("confirm_period", ctx=ctx)
    kept = await choose(
        "confirm_period", ctx=ctx, answer=turn(button="keep"), prompt_state=CONFIRM_STATE
    )
    changed = await choose(
        "confirm_period", ctx=ctx, answer=turn(button="change"), prompt_state=CONFIRM_STATE
    )

    assert isinstance(first, Yield)
    assert first.attempt is None
    assert _used(kept, "ctx.period").value == "CURRENT"
    assert isinstance(changed, Yield)
    assert [o.id for o in changed.question.options] == ["CURRENT", "PREVIOUS"]
    assert changed.attempt == 1
    assert changed.writes == {"ctx.period": None}


SUB = compile_graph(
    """
graph: {id: sub, version: 1, kind: SUBGRAPH, title: Sub}
interface:
  inputs: {ref: {type: string}}
  outcomes: [DONE]
context:
  ref: {type: string, source: CUSTOMER}
entry: ask
nodes:
  ask:
    type: COLLECT
    prompt: ask
    slot: {name: ref, type: string}
    max_attempts: 2
    save_as: ctx.ref
    when_known: {mode: skip, from: input.ref}
    edges: {next: end, exhausted: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Which one?"}}}
"""
)


async def test_a_subgraph_reads_the_carried_value_its_caller_passed() -> None:
    result = await collect("ask", SUB, inputs={"ref": carried("C-9")})

    assert _used(result, "ctx.ref").value == "C-9"


async def test_after_skipping_from_an_input_a_re_entry_asks() -> None:
    saved = carried("C-9", used=True)
    result = await collect("ask", SUB, inputs={"ref": carried("C-9")}, ctx={"ref": saved})

    assert isinstance(result, Yield)


CALLER = compile_graph(
    ROOT_HEADER
    + """
context:
  ref: {type: string, source: CUSTOMER, freshness: 1h}
  result: {type: "map<string, string>", source: COMPUTED}
entry: call
nodes:
  call:
    type: SUBGRAPH
    graph: sub@1
    input: {ref: ctx.ref}
    save_as: ctx.result
    edges: {DONE: end}
  end: {type: COMPLETE, outcome: DONE}
"""
)


async def test_a_subgraph_return_marks_the_carried_input_used_in_the_caller() -> None:
    """Routing back into the subgraph must ask, not skip with the same value again."""
    returned = SubgraphReturn(outcome="DONE")
    node = CALLER.node("call")
    result = await SubgraphExecutor().execute(
        node.spec, context(CALLER, "call", ctx={"ref": carried("C-9")}, returned=returned)
    )
    entered = await SubgraphExecutor().execute(
        node.spec, context(CALLER, "call", ctx={"ref": carried("C-9", used=True)})
    )

    assert _used(result, "ctx.ref").value == "C-9"
    assert isinstance(entered, Enter)
    again = await collect("ask", SUB, inputs=dict(entered.inputs))
    assert isinstance(again, Yield)
