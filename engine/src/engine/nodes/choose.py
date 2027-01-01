"""`CHOOSE`: pick one option from data (`options`) or a fixed list (`choices`) (graph-format §6.4).

The offered options (ids, labels, and item values) are saved with the question, so the
answer is read against what the customer saw even if the underlying facts went stale while
waiting. `first` moves one option to the top; `extra_options` follow `option.<id>` edges; a
fixed answer follows its own `choice.<value>` edge when the node declares one, else `next`.
"""

from typing import ClassVar

from engine.domain.outcome import ChoiceOption
from engine.domain.values import JsonValue, decode_value, encode_value
from engine.expr.unknown import Unknown, Value
from engine.graph.analysis.question_map import listed_choices
from engine.graph.spec.nodes.base import NodeSpecBase
from engine.graph.spec.nodes.choose import NEXT, OPTION_PREFIX, ChooseSpec, choice_label
from engine.nodes.answers import read_choice
from engine.nodes.base import register_node, spec_as
from engine.nodes.context import NodeContext
from engine.nodes.dialogue import ask
from engine.nodes.ports import RenderError
from engine.nodes.prefill import (
    Refused,
    answer_confirm,
    is_confirm_answer,
    known_value,
    offer,
    placed_prefill,
    refuse,
)
from engine.nodes.results import Fail, Follow, NodeResult

type Offer = tuple[ChoiceOption, Value]


@register_node
class ChooseExecutor:
    spec: ClassVar[type[NodeSpecBase]] = ChooseSpec

    async def execute(self, spec: NodeSpecBase, ctx: NodeContext) -> NodeResult:
        node = spec_as(spec, ChooseSpec)
        prefilled = _prefill(node, ctx)
        if prefilled is not None:
            return prefilled
        if ctx.answer is not None and ctx.prompt_state:
            chosen = _read_answer(node, ctx)
            if chosen is not None:
                return chosen
            return _ask_again(node, ctx)
        return _ask_first(node, ctx)


def _ask_first(node: ChooseSpec, ctx: NodeContext) -> NodeResult:
    offers = _offers(node, ctx)
    if isinstance(offers, Fail):
        return offers
    extras = _extras(node, ctx)
    if isinstance(extras, Fail):
        return extras
    options = [option for option, _ in offers] + extras
    state: dict[str, JsonValue] = {
        "options": [
            {
                "id": o.id,
                "label": o.label,
                "description": o.description,
                "value": encode_value(v),
            }
            for o, v in offers
        ],
        "extra": [{"id": o.id, "label": o.label} for o in extras],
    }
    return ask(ctx, node.prompt, attempt=ctx.attempt + 1, options=options, state=state)


def _jumped_here(ctx: NodeContext) -> bool:
    placed = ctx.placed()
    return placed is not None and placed.jump


def _prefill(node: ChooseSpec, ctx: NodeContext) -> NodeResult | None:
    """A carried value used once, or None to choose as usual."""
    when = node.when_known

    def accept(value: Value) -> Value:
        return _carried_choice(node, ctx, value)

    def exit_label(value: Value) -> str:
        return _answer_exit(node, str(value)) if node.choices is not None else NEXT

    if when is None:
        if node.choices is None and not _jumped_here(ctx) and listed_choices(ctx.node) is None:
            # Options from data are never answered from a message, except by a jump
            # back to this menu (the run showed its options earlier) or when their ids
            # can be listed without data (`listed_choices`); a placed answer must
            # still name one of the live options (`_carried_choice`).
            return None
        return placed_prefill(node.save_as, ctx, accept, exit_label, lambda: _ask_first(node, ctx))

    if is_confirm_answer(ctx):
        return answer_confirm(
            when, node.save_as, ctx, accept, exit_label, lambda: _ask_first(node, ctx)
        )
    if ctx.answer is not None:
        return None
    known = known_value(when, node.save_as, ctx, accept)
    if known is None:
        return None
    if isinstance(known, Refused):
        return refuse(when, node.save_as, known, _ask_first(node, ctx))
    return offer(when, node.save_as, ctx, known, exit_label(known.value))


def _carried_choice(node: ChooseSpec, ctx: NodeContext, value: Value) -> Value:
    """The option a carried value names: one of `choices`, or the item of `options` that
    equals it or whose `option_id` is it. None when it names no option."""
    if node.choices is not None:
        return value if isinstance(value, str) and value in node.choices else None
    items = ctx.evaluate("options")
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, Unknown):
            continue
        option_id = ctx.evaluate("option_id", local={"item": item})
        named = not isinstance(option_id, Unknown) and option_id is not None
        if item == value or (named and str(option_id) == str(value)):
            return item
    return None


def _offers(node: ChooseSpec, ctx: NodeContext) -> list[Offer] | Fail:
    offers: list[Offer]
    if node.choices is not None:
        offers = [
            (ChoiceOption(id=c, label=_label(ctx, node.choice_labels, c)), c) for c in node.choices
        ]
    else:
        items = ctx.evaluate("options")
        if not isinstance(items, list):
            return Fail("CHOOSE options are UNKNOWN or not a list")
        offers = []
        for item in items:
            if isinstance(item, Unknown):
                continue
            option_id = ctx.evaluate("option_id", local={"item": item})
            if isinstance(option_id, Unknown) or option_id is None:
                return Fail("CHOOSE option_id is UNKNOWN for an option")
            option = ChoiceOption(
                id=str(option_id),
                label=_label(ctx, node.option_label, item),
                description=_description(ctx, node.option_description, item),
            )
            offers.append((option, item))
    return _first_on_top(node, ctx, offers)


def _first_on_top(node: ChooseSpec, ctx: NodeContext, offers: list[Offer]) -> list[Offer]:
    if node.first is None:
        return offers
    first = ctx.evaluate("first")
    if isinstance(first, Unknown):
        return offers
    top = [offer for offer in offers if offer[0].id == str(first) or offer[1] == first]
    return top[:1] + [offer for offer in offers if offer not in top[:1]]


def _extras(node: ChooseSpec, ctx: NodeContext) -> list[ChoiceOption] | Fail:
    extras: list[ChoiceOption] = []
    for extra in node.extra_options:
        rendered = ctx.render(extra.label)
        if isinstance(rendered, RenderError):
            return Fail(rendered.fail_reason(f"option label '{extra.label}'"))
        extras.append(ChoiceOption(id=extra.id, label=rendered.text))
    return extras


def _label(ctx: NodeContext, response_id: str | None, item: Value) -> str:
    if response_id is None:
        return str(item)
    rendered = ctx.render(response_id, item=item)
    return str(item) if isinstance(rendered, RenderError) else rendered.text


def _description(ctx: NodeContext, response_id: str | None, item: Value) -> str | None:
    """The option's second line, or None when the node has none or it renders empty."""
    if response_id is None:
        return None
    rendered = ctx.render(response_id, item=item)
    if isinstance(rendered, RenderError):
        return None
    text = rendered.text.strip()
    return text or None


def _saved(ctx: NodeContext) -> tuple[list[tuple[ChoiceOption, JsonValue]], list[ChoiceOption]]:
    state = ctx.prompt_state
    offers: list[tuple[ChoiceOption, JsonValue]] = []
    for entry in _entries(state.get("options")):
        description = entry.get("description")
        option = ChoiceOption(
            id=str(entry["id"]),
            label=str(entry["label"]),
            description=description if isinstance(description, str) else None,
        )
        offers.append((option, entry.get("value")))
    extras = [
        ChoiceOption(id=str(e["id"]), label=str(e["label"])) for e in _entries(state.get("extra"))
    ]
    return offers, extras


def _entries(data: JsonValue) -> list[dict[str, JsonValue]]:
    return [entry for entry in data if isinstance(entry, dict)] if isinstance(data, list) else []


def _read_answer(node: ChooseSpec, ctx: NodeContext) -> Follow | None:
    assert ctx.answer is not None
    offers, extras = _saved(ctx)
    chosen = read_choice(ctx.answer, [o for o, _ in offers] + extras)
    if chosen is None:
        return None
    if any(extra.id == chosen for extra in extras):
        return Follow(f"{OPTION_PREFIX}{chosen}", output=chosen)
    value = decode_value(next(v for o, v in offers if o.id == chosen))
    if isinstance(value, Unknown):
        return None
    label = _answer_exit(node, chosen)
    return Follow(label, writes={node.save_as: ctx.new_fact(node.save_as, value)}, output=value)


def _answer_exit(node: ChooseSpec, chosen: str) -> str:
    """The answer's own exit when it is a fixed answer and the node declares that edge."""
    if node.choices is None:
        return NEXT
    own = choice_label(chosen)
    return own if own in node.edges else NEXT


def _ask_again(node: ChooseSpec, ctx: NodeContext) -> NodeResult:
    offers, extras = _saved(ctx)
    options = [o for o, _ in offers] + extras
    return ask(
        ctx, node.prompt, attempt=ctx.attempt + 1, options=options, state=dict(ctx.prompt_state)
    )
