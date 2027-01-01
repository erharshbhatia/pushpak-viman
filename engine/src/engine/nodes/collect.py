"""`COLLECT`: ask for a value, validate it, and retry up to `max_attempts` (ID-6).

Attempts are counted per node in the frame. Each question asked is an attempt: the first
ask, every re-ask after an invalid answer, and a re-entry from a business error (e.g. a
`NOT_FOUND` edge routed back). A crash-recovered visit is not a new attempt because completed
visits never run twice. Past `max_attempts` the node follows `exhausted`.
"""

from decimal import Decimal
from typing import ClassVar

from engine.domain.outcome import SlotSchema
from engine.domain.turn import Turn
from engine.expr.unknown import Value
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.collect import CollectSpec
from engine.nodes.answers import (
    only_yes_or_no,
    read_choice,
    yes_or_no_beside_other_words,
    yes_or_no_in_plain_words,
)
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.dialogue import ask
from engine.nodes.extraction import typed_value
from engine.nodes.ports import SlotValue
from engine.nodes.prefill import (
    CONFIRM_OPTIONS,
    PLACED,
    PLACED_OPTIONS,
    Refused,
    answer_confirm,
    carried_in_own_slot,
    is_confirm_answer,
    known_value,
    offer,
    placed_offer_again,
    placed_prefill,
    refuse,
    typed_at_offer,
)
from engine.nodes.results import Fail, Follow, NodeResult
from engine.nodes.value_fit import Misfit, fit_value

ATTACHMENT = "attachment"


@register_node
class CollectExecutor:
    spec: ClassVar[type[NodeSpecBase]] = CollectSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, CollectSpec)
        limit = _max_attempts(node, ctx)
        if limit is None:
            return Fail("COLLECT max_attempts is not a positive integer")
        prefilled = _prefill(node, ctx, limit)
        if prefilled is not None:
            return prefilled
        answer = ctx.answer
        if answer is None:
            return _ask(node, ctx, limit)
        if _is_attachment_answer(node, ctx, answer):
            return Follow(ATTACHMENT)
        value = await _valid_value(node, ctx, answer)
        if value is None:
            return typed_at_offer(_ask(node, ctx, limit), node.save_as, ctx)
        taken = Follow(
            "next", writes={node.save_as: ctx.new_fact(node.save_as, value)}, output=value
        )
        return typed_at_offer(taken, node.save_as, ctx)


def _prefill(node: CollectSpec, ctx: NodeContext, limit: int) -> NodeResult | None:
    """A carried value used once, or None to collect as usual."""
    when = node.when_known

    def accept(value: Value) -> Value:
        return _carried_value(node, ctx, value)

    def placed(*, dropping_held: bool = False) -> NodeResult | None:
        return placed_prefill(
            node.save_as,
            ctx,
            accept,
            lambda _: "next",
            lambda: _ask(node, ctx, limit),
            _slot(node),
            dropping_held=dropping_held,
        )

    if _typed_at_offer(node, ctx):
        return None
    if _either_at_offer(node, ctx) and (again := placed_offer_again(ctx, _slot(node))):
        return again
    if when is None or (ctx.answer is not None and ctx.prompt_state.get(PLACED) is True):
        return placed()

    if is_confirm_answer(ctx):
        return answer_confirm(
            when, node.save_as, ctx, accept, lambda _: "next", lambda: _ask(node, ctx, limit)
        )
    if ctx.answer is not None:
        return None
    known = known_value(when, node.save_as, ctx, accept)
    if known is None:
        # Nothing carried in at start: a value given earlier may still be offered (a question
        # with `when_known` keeps the keep-or-change).
        return placed()
    if isinstance(known, Refused):
        # The carried value is dropped; a value given earlier is still offered.
        offered = placed(dropping_held=carried_in_own_slot(when, node.save_as))
        return refuse(when, node.save_as, known, offered or _ask(node, ctx, limit))
    return offer(when, node.save_as, ctx, known, "next")


def _typed_at_offer(node: CollectSpec, ctx: NodeContext) -> bool:
    """The customer answered "Earlier you told me …. Is it all right to use it here?" with a
    value of the slot's own form: it is the answer, whichever value it is, not a reason to ask
    again. Told by form alone (the slot's `pattern` and type): a value the node's `validate`
    then refuses is still a typed answer, uses an attempt and gets the node's question. A
    tap, an option typed as it is shown, a plain yes or no and plain words that hold one
    stay answers to the offer; a value whose letters happen to hold a yes or a no word is
    still the value. A slot with no `pattern` cannot tell a value from other words."""
    text = _text_at_offer(node, ctx)
    if text is None or only_yes_or_no(text) or yes_or_no_in_plain_words(text):
        return False
    return typed_value(node.slot, text) is not None


def _either_at_offer(node: CollectSpec, ctx: NodeContext) -> bool:
    """Words typed at the offer that fit the slot's form and also hold a yes or a no word
    beside other words (a name such as "Y Ramesh" at a slot that takes names): they may be
    the value or an answer to the offer, so neither is taken and the offer is asked again."""
    text = _text_at_offer(node, ctx)
    if text is None or not yes_or_no_beside_other_words(text):
        return False
    return typed_value(node.slot, text) is not None


def _text_at_offer(node: CollectSpec, ctx: NodeContext) -> str | None:
    """What was typed at the keep-or-change offer of a slot with a `pattern`; None for a
    tap, an option typed as it is shown, or any other question."""
    answer = ctx.answer
    if (
        answer is None
        or ctx.prompt_state.get(PLACED) is not True
        or node.slot.pattern is None
        or answer.button is not None
        or not answer.text
    ):
        return None
    if any(read_choice(answer, options) for options in (CONFIRM_OPTIONS, PLACED_OPTIONS)):
        return None
    return answer.text


def _carried_value(node: CollectSpec, ctx: NodeContext, value: Value) -> Value:
    """The carried value as the node would take it typed: a text-like value
    goes through `typed_value` (trimmed, the slot's `pattern` with the separator rule, the
    type conversion), then the slot's type and `validate`; None when a typed answer with this
    value would be refused. A slot with a `pattern` takes only text-like values."""
    text_like = isinstance(value, str | int | Decimal) and not isinstance(value, bool)
    if text_like:
        text = format(value, "f") if isinstance(value, Decimal) else str(value)
        value = typed_value(node.slot, text)
        if value is None:
            return None
    elif node.slot.pattern is not None and node.slot.extract != "none":
        return None  # a pattern reads text; a value that is not text-like cannot match
    fitted = fit_value(node.slot.type, value, ctx.graph.local_types)
    if isinstance(fitted, Misfit):
        return None
    validate = node.slot.validate_
    if validate is not None and ctx.evaluate("slot.validate", local={"value": fitted}) is not True:
        return None
    return fitted


def _ask(node: CollectSpec, ctx: NodeContext, limit: int) -> NodeResult:
    attempt = ctx.attempt + 1
    if attempt > limit:
        return Follow("exhausted")
    return ask(ctx, node.retry_prompts.get(attempt, node.prompt), attempt=attempt, slot=_slot(node))


def _slot(node: CollectSpec) -> SlotSchema:
    return SlotSchema(name=node.slot.name, type=node.slot.type, pattern=node.slot.pattern)


def _max_attempts(node: CollectSpec, ctx: NodeContext) -> int | None:
    value = (
        node.max_attempts if isinstance(node.max_attempts, int) else ctx.evaluate("max_attempts")
    )
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def _is_attachment_answer(node: CollectSpec, ctx: NodeContext, answer: Turn) -> bool:
    return bool(answer.attachments) and ATTACHMENT in node.accept and ATTACHMENT in ctx.node.edges


async def _valid_value(node: CollectSpec, ctx: NodeContext, answer: Turn) -> Value:
    extracted = await ctx.extractor.extract(node.slot, answer, models=ctx.models)
    if not isinstance(extracted, SlotValue):
        return None
    if node.slot.validate_ is not None:
        verdict = ctx.evaluate("slot.validate", local={"value": extracted.value})
        if verdict is not True:
            return None
    return extracted.value
