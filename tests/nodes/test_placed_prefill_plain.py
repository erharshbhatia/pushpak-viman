"""A placed value the question cannot use is never a failed answer: when
the node's own check refuses it, or the customer keeps a value that is no longer usable, the
question is asked with its first prompt (attempt 1), never a retry prompt, and the visit's
audit says why."""

from datetime import timedelta

from engine.domain.placement import PlacedAnswer
from engine.nodes.choose import ChooseExecutor
from engine.nodes.collect import CollectExecutor
from engine.nodes.prefill import PLACED_CONFIRM_STATE
from engine.nodes.results import Yield
from tests.nodes.support import NOW, ROOT_HEADER, compile_graph, context, turn

GRAPH = compile_graph(
    ROOT_HEADER
    + """
context:
  reason: {type: string, source: CUSTOMER}
  period: {type: "enum[CURRENT, PREVIOUS]", source: CUSTOMER}
entry: ask_reason
nodes:
  ask_reason:
    type: COLLECT
    prompt: ask
    retry_prompts: {2: ask_again}
    slot: {name: reason, type: string, validate: "size(value) <= 8"}
    max_attempts: 3
    save_as: ctx.reason
    edges: {next: end, exhausted: end}
  pick_period:
    type: CHOOSE
    prompt: ask
    choices: [CURRENT, PREVIOUS]
    save_as: ctx.period
    edges: {next: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask: {mode: TEMPLATE, text: {en: {default: "Tell me in your words."}}}
  ask_again: {mode: TEMPLATE, text: {en: {default: "Sorry, I didn't get that."}}}
"""
)


def placed(node: str, value: str, *, age_s: float = 3600) -> dict[str, PlacedAnswer]:
    key = f"g/{node}"
    return {
        key: PlacedAnswer(
            key=key,
            value=value,
            observed_at=NOW - timedelta(minutes=1),
            max_age=timedelta(seconds=age_s),
            label="",
            confirm="Shall I use it?",
        )
    }


def _outcome(result: Yield) -> object:
    prefilled = result.audit["prefilled"]
    assert isinstance(prefilled, dict)
    return prefilled["outcome"]


async def test_a_placed_value_the_check_refuses_asks_the_first_prompt() -> None:
    ctx = context(GRAPH, "ask_reason", placed=placed("ask_reason", "far too long a reason"))
    result = await CollectExecutor().execute(GRAPH.node("ask_reason").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Tell me in your words."
    assert result.attempt == 1
    assert _outcome(result) == "refused"


async def test_keep_on_a_value_no_longer_usable_asks_the_first_prompt() -> None:
    ctx = context(
        GRAPH,
        "ask_reason",
        placed=placed("ask_reason", "short", age_s=1),
        answer=turn("keep"),
        prompt_state=PLACED_CONFIRM_STATE,
    )
    result = await CollectExecutor().execute(GRAPH.node("ask_reason").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Tell me in your words."
    assert result.attempt == 1


async def test_keep_on_a_menu_value_no_longer_usable_asks_the_menu_plainly() -> None:
    ctx = context(
        GRAPH,
        "pick_period",
        placed=placed("pick_period", "PREVIOUS", age_s=1),
        answer=turn("keep"),
        prompt_state=PLACED_CONFIRM_STATE,
    )
    result = await ChooseExecutor().execute(GRAPH.node("pick_period").spec, ctx)
    assert isinstance(result, Yield)
    assert result.question.prompt.text == "Tell me in your words."
    assert [o.id for o in result.question.options] == ["CURRENT", "PREVIOUS"]
