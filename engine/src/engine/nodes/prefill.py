"""Skip or confirm a question with a value carried in at start.

Shared by `COLLECT` and `CHOOSE` when they declare `when_known`. On the node's first visit in
its frame (no answer, no attempt yet), a fresh carried value at `when_known.from` that has
not been used and that the node itself accepts (`accept`) is used once:

- `skip`: saved to `save_as` marked used, without asking;
- `confirm`: a keep-or-change question worded by `confirm_prompt` (not an attempt);
  `keep` saves as `skip` does, `change` clears the rejected value (or marks a separate `ctx`
  source used) and asks the node's own question, anything else asks the keep-or-change
  question again.

A carried value the node's own check refuses (`COLLECT`: the slot's `pattern`, type and
`validate`, exactly as for a typed answer; `CHOOSE`: not an option) is dropped the same way as
a `change`, and the node asks as usual.

Marking used is an ordinary `ctx` write: a later re-entry, for example a
business-error edge routed back to the question, finds the used value and asks normally. A
separate `ctx` source (`from: ctx.<other>`) is marked used too, so overwriting `save_as` later
does not revive it. An `input.*` source is the caller's: `SUBGRAPH` marks it used in the caller
when the subgraph returns.
Each use is recorded in the visit's result (`audit.prefilled`), without the value.

A question with no `when_known` may use a placed answer instead (`placed_prefill`): one the
placement reading found for exactly this node in an earlier message of the objective
(`NodeContext.placed`). It is used only on the node's first visit in its frame while `save_as` holds
no value (a start input or an earlier answer wins; an empty initial value counts as none), checked
by the node's own `accept`, and saved marked used. A skip states the value in one short line; a text
question with no pattern asks keep-or-change instead of skipping.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum

from engine.domain.facts import Carried, CarriedFrom, Fact, FactSource
from engine.domain.outcome import ChoiceOption, NeedInput, RenderedMessage, SlotSchema
from engine.domain.placement import PlacedAnswer
from engine.domain.values import JsonValue
from engine.expr.unknown import Value
from engine.graph.spec.common import ctx_slot
from engine.graph.spec.nodes.prefill import CONFIRM_MODE, WhenKnownSpec
from engine.nodes.answers import NO, YES, read_choice, read_yes_no
from engine.nodes.context import NodeContext
from engine.nodes.dialogue import ask
from engine.nodes.results import Fail, Follow, NodeResult, Yield

KEEP = "keep"
CHANGE = "change"
CONFIRM_OPTIONS = (ChoiceOption(id=KEEP, label="Yes"), ChoiceOption(id=CHANGE, label="Use another"))
"""A question's own keep-or-change (`when_known: confirm`) asks whether to use the carried
value ("Shall I use the one ending 0001?"), so keep is labelled as the yes it answers and change
as using another ("Yes / Use another"); a typed yes picks keep."""
PLACED_OPTIONS = (ChoiceOption(id=YES, label="Yes"), ChoiceOption(id=NO, label="No"))
"""The engine's own keep-or-change question (a placed or a given value) asks whether to use
the value ("Is it all right to use it here?"), so its options are the yes and the no it asks: a
yes or a no, typed in any language or tapped, answers it the same way."""
PHASE = "phase"
CONFIRM_PHASE = "confirm"
CONFIRM_STATE: dict[str, JsonValue] = {PHASE: CONFIRM_PHASE}


class PrefillOutcome(StrEnum):
    SKIPPED = "skipped"
    KEPT = "kept"
    CHANGED = "changed"
    LAPSED = "lapsed"
    """The customer chose to keep it, but it was no longer usable (stale): the node asks."""
    REFUSED = "refused"
    """The node's own check refused it (as it would a typed answer): dropped, the node asks."""


@dataclass(frozen=True, slots=True)
class Known:
    """A carried value the node accepts: the stored fact and the value the node saves."""

    fact: Fact
    value: Value


@dataclass(frozen=True, slots=True)
class Refused:
    """A fresh, unused carried value the node's own check refuses."""

    fact: Fact


type Accept = Callable[[Value], Value | None]
"""The node's own check of a carried value: the value to save, or None to ask instead."""


def known_value(
    when: WhenKnownSpec, save_as: str, ctx: NodeContext, accept: Accept
) -> Known | Refused | None:
    """The carried value this visit may use, the one it must drop, or None (nothing carried:
    the node asks as usual)."""
    if ctx.attempt != 0:
        return None
    saved = ctx.facts.get(ctx_slot(save_as))
    if saved is not None and saved.provenance.carried is not None and saved.provenance.carried.used:
        return None
    fact = ctx.fresh_fact(when.source_path(save_as))
    carried = fact.provenance.carried if fact is not None else None
    if fact is None or carried is None or carried.used:
        return None
    value = accept(fact.value)
    return Refused(fact=fact) if value is None else Known(fact=fact, value=value)


def is_confirm_answer(ctx: NodeContext) -> bool:
    return ctx.answer is not None and ctx.prompt_state.get(PHASE) == CONFIRM_PHASE


def answer_confirm(
    when: WhenKnownSpec,
    save_as: str,
    ctx: NodeContext,
    accept: Accept,
    exit_label: Callable[[Value], str],
    ask_node: Callable[[], NodeResult],
) -> NodeResult:
    """The answer to the keep-or-change question: keep saves the value, change asks the
    node's own question (`ask_node`), anything else asks the keep-or-change question again."""
    choice = read_keep_or_change(ctx)
    if choice is None:
        return confirm_question(when, ctx)
    known = known_value(when, save_as, ctx, accept)
    if choice == KEEP and isinstance(known, Known):
        return use(when, save_as, known, exit_label(known.value), PrefillOutcome.KEPT)
    outcome = PrefillOutcome.CHANGED if choice == CHANGE else PrefillOutcome.LAPSED
    asked = ask_node()
    if not isinstance(asked, Yield):
        return asked
    carried = known.fact if known is not None else ctx.fresh_fact(when.source_path(save_as))
    writes = _rejected_writes(when, save_as, carried) if choice == CHANGE else {}
    return replace(
        asked,
        audit=prefill_audit(when, save_as, carried, outcome),
        writes={**asked.writes, **writes},
    )


def refuse(when: WhenKnownSpec, save_as: str, refused: Refused, asked: NodeResult) -> NodeResult:
    """First visit with a carried value the node's own check refuses: drop it, as `change`
    does, and ask the node's question (`asked`) as usual. When `asked` is a
    placed answer used at once, its own write to `save_as` stands and the refusal is recorded
    beside it."""
    rejected = _rejected_writes(when, save_as, refused.fact)
    audit = prefill_audit(when, save_as, refused.fact, PrefillOutcome.REFUSED)
    if isinstance(asked, Follow):
        return replace(
            asked,
            writes={**rejected, **asked.writes},
            audit={**asked.audit, "refused": audit["prefilled"]},
        )
    if not isinstance(asked, Yield):
        return asked
    return replace(asked, audit=audit, writes={**asked.writes, **rejected})


def carried_in_own_slot(when: WhenKnownSpec, save_as: str) -> bool:
    """The carried value is read from the slot the question saves to (no `from`)."""
    source = when.source_path(save_as)
    return source.startswith("ctx.") and ctx_slot(source) == ctx_slot(save_as)


def _rejected_writes(
    when: WhenKnownSpec, save_as: str, carried: Fact | None
) -> dict[str, Fact | None]:
    """`change`, or refused by the node: the carried value must not stay readable as the
    answer (a later `has()` or `ACT`) nor be offered again in this frame."""
    source = when.source_path(save_as)
    if not source.startswith("ctx."):
        return {}  # an `input.*` source: SUBGRAPH marks the caller's value used on return
    if ctx_slot(source) == ctx_slot(save_as):
        return {save_as: None}
    return {} if carried is None else {source: _marked_used(carried)}


def _marked_used(fact: Fact) -> Fact:
    carried = fact.provenance.carried
    if carried is None or carried.used:
        return fact
    return Fact(fact.value, replace(fact.provenance, carried=replace(carried, used=True)))


def offer(
    when: WhenKnownSpec, save_as: str, ctx: NodeContext, known: Known, exit_label: str
) -> Follow | Yield | Fail:
    """First visit with a usable carried value: skip, or ask to keep or change it."""
    if when.mode != CONFIRM_MODE:
        return use(when, save_as, known, exit_label, PrefillOutcome.SKIPPED)
    return confirm_question(when, ctx)


def confirm_question(when: WhenKnownSpec, ctx: NodeContext) -> Yield | Fail:
    """The keep-or-change question; asking it is not an attempt."""
    if when.confirm_prompt is None:
        return Fail("when_known confirm has no confirm_prompt")
    asked = ask(ctx, when.confirm_prompt, attempt=1, options=CONFIRM_OPTIONS, state=CONFIRM_STATE)
    return replace(asked, attempt=None) if isinstance(asked, Yield) else asked


def read_keep_or_change(ctx: NodeContext) -> str | None:
    """`keep`, `change`, or None when the answer is neither (yes/no words count)."""
    assert ctx.answer is not None
    chosen = read_choice(ctx.answer, CONFIRM_OPTIONS)
    if chosen is not None:
        return chosen
    said = read_choice(ctx.answer, PLACED_OPTIONS) or read_yes_no(ctx.answer)
    return {YES: KEEP, NO: CHANGE}.get(said) if said is not None else None


def use(
    when: WhenKnownSpec, save_as: str, known: Known, exit_label: str, outcome: PrefillOutcome
) -> Follow:
    """Save the carried value marked used and leave by `exit_label`."""
    carried = known.fact.provenance.carried
    assert carried is not None
    marked = replace(known.fact.provenance, carried=replace(carried, used=True))
    writes: dict[str, Fact | None] = {save_as: Fact(value=known.value, provenance=marked)}
    source = when.source_path(save_as)
    if source.startswith("ctx.") and ctx_slot(source) != ctx_slot(save_as):
        writes[source] = _marked_used(known.fact)
    return Follow(
        exit_label,
        writes=writes,
        output=known.value,
        audit=prefill_audit(when, save_as, known.fact, outcome),
    )


def prefill_audit(
    when: WhenKnownSpec, save_as: str, fact: Fact | None, outcome: PrefillOutcome
) -> dict[str, JsonValue]:
    carried = fact.provenance.carried if fact is not None else None
    return {
        "prefilled": {
            "mode": when.mode,
            "slot": ctx_slot(save_as),
            "origin": carried.origin.value if carried is not None else None,
            "ref": carried.ref if carried is not None else None,
            "outcome": outcome.value,
        }
    }


PLACED = "placed"
PLACED_RESPONSE = "engine.placed"
"""Response id of the engine's own placed-answer lines (worded by the conversation layer)."""
PLACED_CONFIRM_STATE: dict[str, JsonValue] = {PHASE: CONFIRM_PHASE, PLACED: True}


def placed_prefill(
    save_as: str,
    ctx: NodeContext,
    accept: Accept,
    exit_label: Callable[[Value], str],
    ask_node: Callable[[], NodeResult],
    slot: SlotSchema | None = None,
    *,
    dropping_held: bool = False,
) -> NodeResult | None:
    """A placed answer used once by a question with no `when_known`, or None to ask as
    usual. A skip is recorded, never said; a free-text value is kept or changed.
    `slot` is what the node's own question takes: the keep-or-change question carries it, so
    a value typed instead of a yes or a no can be told from other words.
    `dropping_held`: the value `save_as` holds was refused and is being cleared, so it does
    not stand in the placed answer's way."""
    if ctx.answer is not None and ctx.prompt_state.get(PLACED) is True:
        return _answer_placed_confirm(save_as, ctx, accept, exit_label, ask_node, slot)
    if ctx.answer is not None or ctx.attempt != 0:
        return None
    placed = ctx.placed()
    if placed is None or (not dropping_held and _holds_value(ctx, save_as, placed)):
        return None
    value = accept(placed.value)
    if value is None:
        return _audited(ask_node(), save_as, placed, PrefillOutcome.REFUSED)
    if placed.confirm is not None:
        return _placed_question(ctx, placed, slot)
    return _use_placed(save_as, ctx, placed, value, exit_label(value), PrefillOutcome.SKIPPED)


def _holds_value(ctx: NodeContext, save_as: str, placed: PlacedAnswer) -> bool:
    """`save_as` already holds a value (a start input or an earlier answer wins); an empty
    value a graph initialised the slot with counts as nothing. A jump's answer
    replaces the held value once, while the message that asked for the jump is handled:
    decided by turn order, since the held answer and the jump can share one clock reading."""
    fact = ctx.facts.get(ctx_slot(save_as))
    if fact is None or fact.value in (None, "", [], {}):
        return False
    if not placed.jump or _used(fact, placed):
        return True
    if placed.turn is None:
        return fact.provenance.observed_at >= placed.observed_at
    return ctx.turn is None or str(ctx.turn.id) != placed.turn


def _used(fact: Fact, placed: PlacedAnswer) -> bool:
    """The held value is this placed answer, already used."""
    carried = fact.provenance.carried
    return (
        carried is not None
        and carried.origin is CarriedFrom.PLACEMENT
        and carried.ref == _ref(placed)
        and carried.used
        and str(fact.value) == placed.value
    )


def _ref(placed: PlacedAnswer) -> str:
    """How a use of `placed` is marked on the value it saves. A jump's answer belongs to the
    message that asked for the jump: the same answer asked for again by a later
    message is a new one and is used again, while a re-entry within the same message finds
    it used."""
    if placed.jump and placed.turn is not None:
        return f"{placed.key}@{placed.turn}"
    return placed.key


def _answer_placed_confirm(
    save_as: str,
    ctx: NodeContext,
    accept: Accept,
    exit_label: Callable[[Value], str],
    ask_node: Callable[[], NodeResult],
    slot: SlotSchema | None,
) -> NodeResult:
    placed = ctx.placed()
    choice = read_keep_or_change(ctx)
    if choice is None and placed is not None and placed.confirm is not None:
        return _placed_question(ctx, placed, slot)
    value = accept(placed.value) if placed is not None else None
    if choice == KEEP and placed is not None and value is not None:
        return _use_placed(save_as, ctx, placed, value, exit_label(value), PrefillOutcome.KEPT)
    outcome = PrefillOutcome.CHANGED if choice == CHANGE else PrefillOutcome.LAPSED
    return _audited(ask_node(), save_as, placed, outcome)


def _placed_question(ctx: NodeContext, placed: PlacedAnswer, slot: SlotSchema | None) -> Yield:
    """The keep-or-change question; asking it is not an attempt."""
    assert placed.confirm is not None
    question = NeedInput(
        node_id=ctx.node.id,
        node_type=ctx.node.node_type,
        prompt=RenderedMessage(response_id=PLACED_RESPONSE, text=placed.confirm),
        options=PLACED_OPTIONS,
        slot=slot,
    )
    return Yield(question, attempt=None, state=PLACED_CONFIRM_STATE)


def placed_offer_again(ctx: NodeContext, slot: SlotSchema | None) -> NodeResult | None:
    """The keep-or-change question once more, for a reply that is neither clearly an answer
    to it nor clearly a value; None when the placed answer is no longer there."""
    placed = ctx.placed()
    if placed is None or placed.confirm is None:
        return None
    return _placed_question(ctx, placed, slot)


def _use_placed(
    save_as: str,
    ctx: NodeContext,
    placed: PlacedAnswer,
    value: Value,
    exit_label: str,
    outcome: PrefillOutcome,
) -> Follow:
    """The skip is recorded in the visit audit (with the masked label), never said."""
    fact = ctx.new_fact(save_as, value, source=FactSource.CUSTOMER)
    carried = Carried(origin=CarriedFrom.PLACEMENT, ref=_ref(placed), used=True)
    return Follow(
        exit_label,
        writes={save_as: Fact(value, replace(fact.provenance, carried=carried))},
        output=value,
        audit=_placed_audit(save_as, placed, outcome),
    )


def typed_at_offer(result: NodeResult, save_as: str, ctx: NodeContext) -> NodeResult:
    """The visit that takes what was typed at the keep-or-change question records how the
    offer ended: kept when the offered value itself was typed, changed otherwise (also when
    what was typed is then refused and the node asks)."""
    placed = ctx.placed()
    if placed is None or ctx.prompt_state.get(PLACED) is not True:
        return result
    if not isinstance(result, Follow | Yield):
        return result
    same = isinstance(result, Follow) and str(result.output) == placed.value
    outcome = PrefillOutcome.KEPT if same else PrefillOutcome.CHANGED
    return replace(result, audit={**result.audit, **_placed_audit(save_as, placed, outcome)})


def _audited(
    asked: NodeResult, save_as: str, placed: PlacedAnswer | None, outcome: PrefillOutcome
) -> NodeResult:
    if not isinstance(asked, Yield) or placed is None:
        return asked
    return replace(asked, audit=_placed_audit(save_as, placed, outcome))


def _placed_audit(
    save_as: str, placed: PlacedAnswer, outcome: PrefillOutcome
) -> dict[str, JsonValue]:
    return {
        "prefilled": {
            "mode": "confirm" if placed.confirm is not None else "skip",
            "slot": ctx_slot(save_as),
            "origin": CarriedFrom.PLACEMENT.value,
            "ref": placed.key,
            "outcome": outcome.value,
            "label": placed.label,
        }
    }
