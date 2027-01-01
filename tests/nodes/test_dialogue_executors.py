"""COLLECT, CONFIRM, CHOOSE, INFORM, RESPOND executors (ID-6 attempts, deterministic answers)."""

from decimal import Decimal

from engine.domain.facts import FactSource
from engine.domain.turn import Attachment
from engine.nodes.choose import ChooseExecutor
from engine.nodes.collect import CollectExecutor
from engine.nodes.confirm import ConfirmExecutor
from engine.nodes.inform import InformExecutor
from engine.nodes.respond import RespondExecutor
from engine.nodes.results import Fail, Follow, Yield
from tests.nodes.support import ROOT_HEADER, compile_graph, context, fact, turn

GRAPH = compile_graph(
    ROOT_HEADER
    + """
context:
  amount: {type: decimal, source: CUSTOMER}
  offers: {type: "list<local.Offer>", source: ENTERPRISE}
  chosen: {type: local.Offer, source: CUSTOMER}
  method: {type: string, source: CUSTOMER}
  last: {type: string, source: CUSTOMER}
types:
  Offer:
    fields:
      code: {type: string}
      label: {type: string}
entry: ask_amount
nodes:
  ask_amount:
    type: COLLECT
    prompt: ask_amount
    retry_prompts: {2: ask_amount_again}
    slot: {name: amount, type: decimal, extract: pattern, pattern: "\\\\d+(\\\\.\\\\d+)?", validate: "value > 0"}
    accept: [text, attachment]
    max_attempts: 2
    save_as: ctx.amount
    edges: {next: sure, exhausted: end, attachment: end}
  sure:
    type: CONFIRM
    prompt: sure
    edges: {"yes": pick, "no": end}
  pick:
    type: CHOOSE
    prompt: pick
    options: ctx.offers
    option_id: "item.code"
    option_label: offer_label
    option_description: offer_desc
    first: "ctx.last"
    extra_options: [{id: none, label: none_label}]
    save_as: ctx.chosen
    edges: {next: end, option.none: end}
  method:
    type: CHOOSE
    prompt: pick
    choices: [UPI, CARD]
    save_as: ctx.method
    edges: {next: end}
  method_routed:
    type: CHOOSE
    title: How to pay
    prompt: pick
    choices: [UPI, CARD, QR]
    save_as: ctx.method
    edges: {choice.UPI: tell, next: end}
  tell:
    type: INFORM
    message: amount_msg
    edges: {next: end}
  reply:
    type: RESPOND
    message: amount_msg
    edges: {next: end}
  end: {type: COMPLETE, outcome: DONE}
responses:
  ask_amount: {mode: TEMPLATE, text: {en: {default: "How much?"}}}
  ask_amount_again: {mode: TEMPLATE, text: {en: {default: "A positive number, please."}}}
  sure: {mode: TEMPLATE, text: {en: {default: "Sure about {{ ctx.amount | inr }}?"}}}
  pick: {mode: TEMPLATE, text: {en: {default: "Pick one"}}}
  offer_label: {mode: TEMPLATE, text: {en: {default: "{{ item.label }} ({{ item.code }})"}}}
  offer_desc: {mode: TEMPLATE, text: {en: {default: "{% if item.code == 'A1' %}The first offer in full{% endif %}"}}}
  none_label: {mode: TEMPLATE, text: {en: {default: "None of these"}}}
  amount_msg: {mode: TEMPLATE, text: {en: {default: "Amount {{ ctx.amount | inr }}", whatsapp: "*{{ ctx.amount }}*"}}}
"""
)
OFFERS = fact(
    [{"code": "A1", "label": "First"}, {"code": "B2", "label": "Second"}],
    source=FactSource.ENTERPRISE,
)


async def test_collect_asks_first_with_its_prompt_and_counts_the_attempt() -> None:
    result = await CollectExecutor().execute(
        GRAPH.node("ask_amount").spec, context(GRAPH, "ask_amount")
    )
    assert isinstance(result, Yield)
    assert result.attempt == 1
    assert result.question.prompt.text == "How much?"
    assert result.question.slot is not None
    assert result.question.slot.name == "amount"


async def test_collect_accepts_a_valid_answer_converted_to_the_slot_type() -> None:
    ctx = context(GRAPH, "ask_amount", attempts={"ask_amount": 1}, answer=turn("pay 250.50 now"))
    result = await CollectExecutor().execute(GRAPH.node("ask_amount").spec, ctx)
    assert isinstance(result, Follow)
    assert result.label == "next"
    written = result.writes["ctx.amount"]
    assert written is not None
    assert written.value == Decimal("250.50")
    assert written.provenance.source is FactSource.CUSTOMER


async def test_collect_reasks_with_the_retry_prompt_then_is_exhausted() -> None:
    spec = GRAPH.node("ask_amount").spec
    invalid = context(GRAPH, "ask_amount", attempts={"ask_amount": 1}, answer=turn("0"))
    retry = await CollectExecutor().execute(spec, invalid)
    assert isinstance(retry, Yield)
    assert (retry.attempt, retry.question.prompt.text) == (2, "A positive number, please.")
    last = context(GRAPH, "ask_amount", attempts={"ask_amount": 2}, answer=turn("nothing"))
    assert await CollectExecutor().execute(spec, last) == Follow("exhausted")


async def test_collect_routes_an_attachment_to_its_attachment_edge() -> None:
    photo = turn(None)
    photo = type(photo)(
        id=photo.id, attachments=(Attachment(media_type="image/jpeg", sha256="ab", size_bytes=3),)
    )
    ctx = context(GRAPH, "ask_amount", attempts={"ask_amount": 1}, answer=photo)
    assert await CollectExecutor().execute(GRAPH.node("ask_amount").spec, ctx) == Follow(
        "attachment"
    )


async def test_confirm_reads_buttons_and_clear_text_and_reasks_otherwise() -> None:
    spec = GRAPH.node("sure").spec
    amount = {"amount": fact(Decimal("1200"))}
    button = await ConfirmExecutor().execute(
        spec, context(GRAPH, "sure", ctx=amount, answer=turn(button="no"))
    )
    text = await ConfirmExecutor().execute(
        spec, context(GRAPH, "sure", ctx=amount, answer=turn("yes please"))
    )
    unclear = await ConfirmExecutor().execute(
        spec, context(GRAPH, "sure", ctx=amount, answer=turn("maybe not yes"))
    )
    assert button == Follow("no", output=False)
    assert text == Follow("yes", output=True)
    assert isinstance(unclear, Yield)
    assert unclear.question.prompt.text == "Sure about ₹1,200.00?"
    assert [o.id for o in unclear.question.options] == ["yes", "no"]


async def test_choose_offers_items_with_first_on_top_and_saves_what_was_shown() -> None:
    ctx = context(GRAPH, "pick", ctx={"offers": OFFERS, "last": fact("B2")})
    asked = await ChooseExecutor().execute(GRAPH.node("pick").spec, ctx)
    assert isinstance(asked, Yield)
    assert [(o.id, o.label) for o in asked.question.options] == [
        ("B2", "Second (B2)"),
        ("A1", "First (A1)"),
        ("none", "None of these"),
    ]
    answered = context(GRAPH, "pick", answer=turn("2"), prompt_state=asked.state)
    chosen = await ChooseExecutor().execute(GRAPH.node("pick").spec, answered)
    assert isinstance(chosen, Follow)
    written = chosen.writes["ctx.chosen"]
    assert written is not None
    assert written.value == {"code": "A1", "label": "First"}


async def test_choose_gives_each_option_its_description_and_keeps_it_when_asking_again() -> None:
    ctx = context(GRAPH, "pick", ctx={"offers": OFFERS})
    asked = await ChooseExecutor().execute(GRAPH.node("pick").spec, ctx)
    assert isinstance(asked, Yield)
    assert [(o.id, o.description) for o in asked.question.options] == [
        ("A1", "The first offer in full"),
        ("B2", None),
        ("none", None),
    ]
    unclear = context(GRAPH, "pick", answer=turn("the blue one"), prompt_state=asked.state)
    again = await ChooseExecutor().execute(GRAPH.node("pick").spec, unclear)
    assert isinstance(again, Yield)
    assert [o.description for o in again.question.options] == [
        "The first offer in full",
        None,
        None,
    ]


async def test_choose_follows_an_extra_option_edge_and_reasks_when_unclear() -> None:
    ctx = context(GRAPH, "pick", ctx={"offers": OFFERS})
    asked = await ChooseExecutor().execute(GRAPH.node("pick").spec, ctx)
    assert isinstance(asked, Yield)
    none = context(GRAPH, "pick", answer=turn(button="none"), prompt_state=asked.state)
    assert await ChooseExecutor().execute(GRAPH.node("pick").spec, none) == Follow(
        "option.none", output="none"
    )
    unclear = context(GRAPH, "pick", answer=turn("the blue one"), prompt_state=asked.state)
    again = await ChooseExecutor().execute(GRAPH.node("pick").spec, unclear)
    assert isinstance(again, Yield)
    assert again.state == asked.state


async def test_choose_with_static_choices_saves_the_choice() -> None:
    asked = await ChooseExecutor().execute(GRAPH.node("method").spec, context(GRAPH, "method"))
    assert isinstance(asked, Yield)
    answered = context(GRAPH, "method", answer=turn("card"), prompt_state=asked.state)
    chosen = await ChooseExecutor().execute(GRAPH.node("method").spec, answered)
    assert isinstance(chosen, Follow)
    written = chosen.writes["ctx.method"]
    assert written is not None
    assert written.value == "CARD"
    assert chosen.label == "next"


async def test_choose_routes_a_fixed_answer_to_its_own_exit_else_next() -> None:
    """`choice.UPI` is declared, so UPI follows it; CARD has no exit of its own and
    follows `next`. Both save the answer. The node's `title` changes nothing."""
    spec = GRAPH.node("method_routed").spec
    asked = await ChooseExecutor().execute(spec, context(GRAPH, "method_routed"))
    assert isinstance(asked, Yield)
    results = {}
    for answer in ("upi", "card"):
        answered = context(GRAPH, "method_routed", answer=turn(answer), prompt_state=asked.state)
        results[answer] = await ChooseExecutor().execute(spec, answered)
    upi, card = results["upi"], results["card"]
    assert isinstance(upi, Follow)
    assert isinstance(card, Follow)
    assert (upi.label, upi.output) == ("choice.UPI", "UPI")
    assert (card.label, card.output) == ("next", "CARD")
    for result, value in ((upi, "UPI"), (card, "CARD")):
        written = result.writes["ctx.method"]
        assert written is not None
        assert written.value == value


async def test_choose_fails_when_its_options_are_unknown() -> None:
    result = await ChooseExecutor().execute(GRAPH.node("pick").spec, context(GRAPH, "pick"))
    assert isinstance(result, Fail)


async def test_inform_and_respond_render_their_message() -> None:
    amount = {"amount": fact(Decimal("1234567.5"))}
    informed = await InformExecutor().execute(
        GRAPH.node("tell").spec, context(GRAPH, "tell", ctx=amount)
    )
    replied = await RespondExecutor().execute(
        GRAPH.node("reply").spec, context(GRAPH, "reply", ctx=amount)
    )
    assert isinstance(informed, Follow)
    assert isinstance(replied, Follow)
    assert informed.messages[0].text == "Amount ₹12,34,567.50"
    assert replied.messages[0].response_id == "amount_msg"


async def test_respond_fails_rather_than_render_a_missing_value() -> None:
    result = await RespondExecutor().execute(GRAPH.node("reply").spec, context(GRAPH, "reply"))
    assert isinstance(result, Fail)
    assert "amount_msg" in result.reason
