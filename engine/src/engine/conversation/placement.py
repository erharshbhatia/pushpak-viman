"""The placement reading: which later questions of a
workflow a typed message already answers.

The rules decide when it runs (`HandleTurn`): when a plan starts a workflow from typed text, and
when typed text does not answer the active run's pending question. The model sees the workflow map
(`graph.analysis.question_map`) and the message and proposes answers, each quoting the message; code
keeps only what checks out (`checked`): a mapped question, a quote found in the message, an option
id the question offers, a text value found in the message that fits the question's pattern. The
question's own node checks the value again when it is used (`engine.nodes.prefill.placed_prefill`).
One attempt with the reading's first model within the request's limit (`start_timeout_s` for a
start, `timeout_s` for text that does not fit); on any failure nothing is placed: today's behaviour.

The model sees the map in the shape `MapShape` gives it (`shaped`): questions before the
first boundary in full, later ones in brief, at most `max_questions`. Code checks proposals
against the same shaped map, so a question not sent is never placed.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from engine.conversation.given_values import (
    GivenValue,
    first_of_slot,
    fits,
    for_same_thing,
    holds_value_for,
)
from engine.conversation.placement_prompt import instructions_for
from engine.conversation.reader import ReadingBudget, run_chain
from engine.conversation.value_reading import MASK_KEEP
from engine.domain.clock import Clock
from engine.expr.functions import mask
from engine.graph.analysis.question_map import (
    MAX_PROMPT,
    LabelRenderer,
    MapOption,
    MapQuestion,
    WorkflowMap,
    WorkflowMapCache,
)
from engine.graph.compiled import CompiledGraph, GraphRef
from engine.graph.registry import GraphRegistry
from engine.models.port import (
    AgentBudget,
    AgentRequest,
    AgentRunner,
    ModelCallScope,
    ModelPurpose,
)
from engine.models.tiers import ModelChain, Tier, TierConfig
from engine.observability.logging import get_logger
from engine.runtime.jumps import VisitedMenu

log = get_logger(__name__)

MAX_ANSWERS = 6
MAX_REUSE = 24
"""The most (question, given value) pairs judged in one placement call."""

Trigger = Literal["start", "unfit", "ahead", "return"]
"""What ran the placement reading: a start, text that does not fit, text that
answers the pending question in part, or a return to a run's pending question (a paused run resumed,
a held question brought to the front), where only values given earlier are offered
(`given_offer`)."""


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ProposedAnswer(_Strict):
    question: str = Field(description="The key of a listed question the message answers.")
    value: str = Field(description="An option id, or the value as the customer wrote it.")
    quote: str = Field(description="The exact words of the message that give the answer.")


class ProposedReuse(_Strict):
    question: str = Field(description="The key of a question that lists the given value.")
    given: str = Field(description="The id of a given value the question lists.")
    same: bool = Field(
        description="True when the question asks for the same thing the value was given for."
    )
    means_other: bool = Field(
        default=False,
        description=(
            "True when the message says the customer now means a different one than the"
            " earlier value, or another of the same kind."
        ),
    )
    quote: str = Field(
        default="",
        description="The words of the message that point to it; empty when none do.",
    )


class Placement(_Strict):
    request: str = Field(
        default="",
        description=(
            "The exact words of the message that say what the customer wants done; empty when"
            " the message only gives details."
        ),
    )
    answers: list[ProposedAnswer] = Field(default_factory=list, max_length=MAX_ANSWERS)
    reuse: list[ProposedReuse] = Field(default_factory=list, max_length=MAX_REUSE)


class KeptAnswer(_Strict):
    key: str
    value: str
    label: str
    """What was used, for logs, the audit and the start acknowledgement: the
    option's label, or the value masked."""
    free_text: bool = False
    """A text question with no pattern: offered keep-or-change, never skipped."""
    origin: Literal["message", "given"] = "message"
    """`given` is a value the customer gave earlier in the conversation; it is
    always offered keep-or-change."""
    referred: bool = False
    """A given value the message points to. Pointed to in a reply at the question it is
    offered at, it is offered even after the run answered its offer."""
    given_from: str | None = None
    """The question a given value was given at."""
    shown: str | None = None
    """A given value as its offer shows it to the customer (`GivenValue.shown`: their own
    value, masked when personal). Only the offer's wording uses it; `label` is what logs,
    the audit, traces and models see."""


class PlacementRecord(_Strict):
    """What the placement reading did on a turn (stored with the turn's understanding, so a
    replayed plan places the same answers)."""

    trigger: Trigger
    graph: str
    intent: str | None = None
    """The intent the plan starts."""
    objective: UUID | None = None
    """The objective the answers are kept on when it exists before dispatch: the active one, the one
    returned to, or a queued one started."""
    answers: list[KeptAnswer] = Field(default_factory=list)
    proposed: int = 0
    dropped: list[str] = Field(default_factory=list)
    """`<key>:<reason>` of each proposal code refused (no values: they may be personal)."""
    ms: int = 0
    failure: str | None = None
    jump: str | None = None
    """The key of a menu the run asked before that an answer picks another
    option of: the run is moved back to it (`Jump`)."""
    given: int = 0
    """How many given values were sent (no values)."""
    offered_at: str | None = None
    """The key of the pending question a given value is offered at; dispatch
    asks that question afresh (`PENDING_QUESTION`) so the question itself offers it."""


@dataclass(frozen=True, slots=True, kw_only=True)
class PlacementRequest:
    tenant_id: str
    conversation_id: UUID
    turn_id: UUID | None
    """The message being handled; None when no message asks (the listener's hand-over of the
    background request after a wake)."""
    text: str
    map: WorkflowMap
    pending: str | None = None
    """The key of the question on screen, shown so it is not answered."""
    asked_before: frozenset[str] = frozenset()
    """Keys of menus the run already asked (marked for the model; the jump
    prompt is used when there are any)."""
    chosen: Mapping[str, str] = field(default_factory=dict)
    """Per menu asked before, the option the customer took there, when recorded (marked for
    the model: a jump picks a different one)."""
    timeout_s: float
    """The limit of the one model attempt."""
    given: tuple[GivenValue, ...] = ()
    """Values the customer gave earlier in the conversation that fit a question
    of the map (sent by shape and meaning only, never the value)."""
    meaning: str = ""
    """What the message says, in plain English, from the turn's reading
    (`Request.means`); context only, every quote still comes from `text`."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Placed:
    placement: Placement | None
    """None: no model answered in time (nothing is placed)."""
    ms: int
    failure: str | None = None


class Placer(Protocol):
    async def place(self, request: PlacementRequest) -> Placed: ...


MAX_MODEL_CALLS = 2
"""Model calls in the one placement attempt: one `submit_result`, plus one corrected call
after a schema error (as in the reading, `ReadingBudgetSettings`). With one, a schema error
ended the attempt as BUDGET_EXCEEDED. The attempt's time limit still bounds both."""


class ModelPlacer:
    """Implements `Placer`: one attempt on the reading's first model within the request's
    limit (the reading tier)."""

    def __init__(self, runner: AgentRunner, *, chain: ModelChain, clock: Clock) -> None:
        if not chain:
            raise ValueError("the placement reading needs a model")
        self._runner = runner
        self._chain = chain[:1]
        self._clock = clock

    async def place(self, request: PlacementRequest) -> Placed:
        jumps = bool(request.asked_before)
        # Options of menus asked before always show the question each
        # leads to next (`WorkflowMap.then`).
        instructions, version = instructions_for(
            jumps=jumps, paths=jumps, given=bool(request.given), meaning=bool(request.meaning)
        )
        scope = ModelCallScope(
            tenant_id=request.tenant_id,
            purpose=ModelPurpose.UNDERSTANDING,
            prompt_ref=version,
            conversation_id=request.conversation_id,
            turn_id=request.turn_id,
        )
        model_input = render_input(
            request.map,
            request.text,
            request.pending,
            asked_before=request.asked_before,
            chosen=request.chosen,
            paths=jumps,
            given=request.given,
            meaning=request.meaning,
        )

        def ask(model: TierConfig, cap: float) -> AgentRequest[Placement]:
            return AgentRequest(
                tier=Tier.BINDING,
                model=model,
                output_schema=Placement,
                instructions=instructions,
                input=model_input,
                budget=AgentBudget(
                    max_tool_calls=0, max_model_calls=MAX_MODEL_CALLS, timeout_s=cap
                ),
                scope=scope,
            )

        value, attempts = await run_chain(
            self._runner,
            self._chain,
            ask,
            budget=ReadingBudget(
                timeout_s=request.timeout_s,
                primary_attempt_s=request.timeout_s,
                min_attempt_s=min(0.3, request.timeout_s),
                max_model_calls=MAX_MODEL_CALLS,
            ),
            clock=self._clock,
            event="placement",
        )
        ms = sum(a.ms for a in attempts)
        failure = next((a.failure.value for a in attempts if a.failure is not None), None)
        return Placed(placement=value, ms=ms, failure=failure if value is None else None)


class NoPlacer:
    """Implements `Placer`: places nothing (tests that do not exercise placement)."""

    async def place(self, request: PlacementRequest) -> Placed:
        return Placed(placement=None, ms=0)


@dataclass(frozen=True, slots=True, kw_only=True)
class MapShape:
    """How much of the map the model sees (`conversation.placement`)."""

    brief: bool = True
    brief_prompt_chars: int = 80
    max_questions: int = 16


def shaped(
    workflow: WorkflowMap, shape: MapShape, *, keep: frozenset[str] = frozenset()
) -> WorkflowMap:
    """Questions with options first (they decide what the customer wants; a cap
    filled by questions that only gather details lost them), then early before later,
    nearer first; early ones in full, later ones (after a boundary) with a short prompt when
    `brief`; at most `max_questions`. Option ids and labels are always kept: they are what
    code checks a proposal against. Questions in `keep` (those a given value
    fits) come first of all, so the cap never drops them."""
    ordered = sorted(
        workflow.questions, key=lambda q: (q.key not in keep, not q.options, not q.early, q.reach)
    )
    kept = [
        q
        if q.early or not shape.brief
        else replace(q, prompt=_brief(q.prompt, shape.brief_prompt_chars))
        for q in ordered[: shape.max_questions]
    ]
    return replace(workflow, questions=tuple(kept))


def _brief(prompt: str, chars: int) -> str:
    return prompt if len(prompt) <= chars else prompt[:chars].rstrip() + "…"


def render_input(
    workflow: WorkflowMap,
    text: str,
    pending: str | None,
    *,
    asked_before: frozenset[str] = frozenset(),
    chosen: Mapping[str, str] = MappingProxyType({}),
    paths: bool = False,
    given: Sequence[GivenValue] = (),
    meaning: str = "",
) -> str:
    """The model's input. A menu asked before is marked and listed first, with the option the
    customer took there marked `chosen` (a jump is another option of it).
    Given values are listed by where they were given, what they hold and their
    form, never by value; a question lists the given values that fit it (`given_fits`)."""
    shown = [q for q in workflow.questions if q.key != pending]
    # Menus asked before come first: a jump is judged against them (the rest are later
    # questions the message may answer ahead).
    shown.sort(key=lambda q: q.key not in asked_before)
    pairs = _pairs(shown, given)
    questions = [
        _question_view(
            q,
            asked=q.key in asked_before,
            chosen=chosen.get(q.key),
            then=workflow.then_of(q.key) if paths and q.key in asked_before else None,
            given=pairs.get(q.key, ()),
        )
        for q in shown
    ]
    data: dict[str, object] = {"message": text, "questions": questions}
    if meaning:
        data["meaning"] = meaning
    if pending is not None:
        data["question_on_screen"] = pending
    if given:
        data["given"] = [_given_view(g) for g in given]
    return json.dumps(data, ensure_ascii=False, indent=1)


def _pairs(questions: Sequence[MapQuestion], given: Sequence[GivenValue]) -> dict[str, list[str]]:
    """Per question, the ids of the given values that fit it, at most `MAX_REUSE` pairs in
    all (newest values first, questions in map order)."""
    found: dict[str, list[str]] = {}
    count = 0
    for value in given:
        for question in questions:
            if count >= MAX_REUSE:
                return found
            if fits(value, question):
                found.setdefault(question.key, []).append(value.id)
                count += 1
    return found


def _given_view(given: GivenValue) -> dict[str, object]:
    view: dict[str, object] = {"id": given.id, "asked_for": given.asks}
    if given.describe:
        view["holds"] = given.describe
    view["type"] = given.slot_type or "string"
    view["form"] = given.form
    return view


def _question_view(
    question: MapQuestion,
    *,
    asked: bool = False,
    chosen: str | None = None,
    then: Mapping[str, str] | None = None,
    given: Sequence[str] = (),
) -> dict[str, object]:
    view: dict[str, object] = {"key": question.key, "asks": question.prompt}
    if given:
        view["given_fits"] = list(given)
    if asked:
        view["asked_before"] = True
    if question.options:
        view["options"] = [
            {
                "id": o.id,
                "label": o.label,
                **({"chosen": True} if asked and o.id == chosen else {}),
                **({"then_asks": then[o.id]} if then and then.get(o.id) else {}),
            }
            for o in question.options
        ]
    else:
        view["type"] = question.slot_type
        if question.slot_pattern is not None:
            view["pattern"] = question.slot_pattern
    return view


def checked(
    workflow: WorkflowMap,
    text: str,
    placement: Placement,
    *,
    pending: str | None = None,
    trigger: Trigger = "unfit",
) -> tuple[list[KeptAnswer], list[str]]:
    """The proposals code keeps, and `<key>:<reason>` for each it drops. One quote answers
    one menu: a menu that the option kept at another menu leads
    to next is dropped (`same_words`) when its quote overlaps that menu's: the words that chose an
    option never also answer the question that option leads to.

    The request is never a free-text answer: a value for a question
    without options and without a pattern is dropped when every place it occurs in the message
    overlaps the request words (`request_words`); on a start, when the request words are
    missing or not in the message, every such value is dropped (`request_unknown`): a start
    always has a request, so the model gave no evidence the value is a detail. Menus may still
    be picked by the request, and a patterned value proves itself by its pattern."""
    said = normalised(text)
    spans = _spans(said, normalised(placement.request))
    kept: dict[str, KeptAnswer] = {}
    quotes: dict[str, str] = {}
    dropped: list[str] = []
    for proposal in placement.answers:
        question = workflow.question(proposal.question)
        reason = _refusal(question, proposal, said, pending, kept)
        if reason is None and question is not None and question.free_text:
            reason = _request_refusal(said, normalised(proposal.value), spans, trigger)
        if reason is not None or question is None:
            dropped.append(f"{proposal.question}:{reason}")
            continue
        option = question.option(proposal.value)
        value = option.id if option is not None else proposal.value.strip()
        kept[question.key] = KeptAnswer(
            key=question.key,
            value=value,
            label=option.label if option is not None else str(mask(value, MASK_KEEP)),
            free_text=question.free_text,
        )
        quotes[question.key] = normalised(proposal.quote)
    for key in _followed(workflow, kept, quotes):
        del kept[key]
        dropped.append(f"{key}:same_words")
    return list(kept.values()), dropped


def _named(
    workflow: WorkflowMap, proposals: Sequence[ProposedReuse]
) -> list[tuple[ProposedReuse, MapQuestion | None]]:
    """Each proposal with the question it names. A key written with something stuck to it
    ("key,", "key,quote:", two keys in one field) still names its mapped questions."""
    named: list[tuple[ProposedReuse, MapQuestion | None]] = []
    for proposal in proposals:
        exact = workflow.question(proposal.question)
        parts = () if exact else re.split(r"[\s,;:]+", proposal.question)
        found = [q for part in parts if (q := workflow.question(part)) is not None]
        named += [(proposal, q) for q in found] or [(proposal, exact)]
    return named


def checked_reuse(
    workflow: WorkflowMap,
    text: str,
    placement: Placement | None,
    given: Sequence[GivenValue],
    *,
    answered: frozenset[str] = frozenset(),
    pending: str | None = None,
) -> tuple[list[KeptAnswer], list[str]]:
    """The given values code keeps for questions, and `<key>:given.<reason>` for
    each proposal it drops. An answer in the message (`answered`) always wins; the value must
    fit the question by structure (`given_values.fits`). A quote only marks the answer
    `referred` when it is in the message: the customer is asked keep-or-change in
    any case, so a misquoted reuse is not dropped. A pair judged not the same is no
    proposal, except where the declarations say it is the same thing (`same_thing`):
    that value is kept whatever the model judged, or when it did not answer (`placement`
    None), unless the message says another one is meant or may hold the value itself."""
    said = normalised(text)
    by_id = {g.id: g for g in given}
    kept: dict[str, KeptAnswer] = {}
    dropped: list[str] = []
    proposals = placement.reuse if placement is not None else []
    for proposal, question in _named(workflow, proposals):
        if not proposal.same:
            continue
        value = by_id.get(proposal.given.strip())
        quote = normalised(proposal.quote)
        reason: str | None = None
        if value is None:
            reason = "unknown"
        elif proposal.means_other:
            reason = "other"
        elif question is None:
            reason = "unmapped"
        elif question.key == pending:
            reason = "pending"
        elif question.key in answered:
            reason = "answered"
        elif question.key in kept:
            reason = "duplicate"
        elif not fits(value, question):
            reason = "fit"
        if reason is not None or value is None or question is None:
            dropped.append(f"{proposal.question}:given.{reason}")
            continue
        kept[question.key] = KeptAnswer(
            key=question.key,
            value=value.value,
            label=value.label,
            shown=value.shown,
            free_text=question.free_text,
            origin="given",
            referred=bool(quote) and quote in said,
            given_from=value.source,
        )
    moved_on = {p.given.strip() for p in proposals if p.means_other}
    for question in workflow.questions:
        if question.key in kept or question.key in answered or question.key == pending:
            continue
        if not first_of_slot(workflow, question) or holds_value_for(text, question):
            continue
        latest = for_same_thing(given, workflow, question)
        if latest is None or latest.id in moved_on:
            continue
        kept[question.key] = KeptAnswer(
            key=question.key,
            value=latest.value,
            label=latest.label,
            shown=latest.shown,
            free_text=question.free_text,
            origin="given",
            given_from=latest.source,
        )
    return list(kept.values()), dropped


def _followed(
    workflow: WorkflowMap, kept: Mapping[str, KeptAnswer], quotes: Mapping[str, str]
) -> list[str]:
    """Kept menus that another kept menu's option leads to, answered by overlapping words."""
    found: list[str] = []
    for key, answer in kept.items():
        question = workflow.question(key)
        option = question.option(answer.value) if question is not None else None
        if question is None or option is None or not option.leads_to:
            continue
        for other in kept:
            then = workflow.question(other)
            if (
                then is None
                or other == key
                or other in found
                or not then.options
                or then.graph != question.graph
                or then.node_id != option.leads_to
            ):
                continue
            a, b = quotes[key], quotes[other]
            if a in b or b in a:
                found.append(other)
    return found


def _refusal(
    question: MapQuestion | None,
    proposal: ProposedAnswer,
    said: str,
    pending: str | None,
    kept: Mapping[str, KeptAnswer],
) -> str | None:
    if question is None:
        return "unmapped"
    if question.key == pending:
        return "pending"
    if question.key in kept:
        return "duplicate"
    quote = normalised(proposal.quote)
    if not quote or quote not in said:
        return "quote"
    if question.options:
        return None if question.option(proposal.value) is not None else "option"
    value = proposal.value.strip()
    if not value or normalised(value) not in said:
        return "value"
    if question.slot_pattern is not None and not _matches(question.slot_pattern, value):
        return "pattern"
    return None


def _spans(said: str, part: str) -> list[tuple[int, int]]:
    """Every (start, end) where `part` occurs in `said` (overlapping occurrences included)."""
    if not part:
        return []
    found: list[tuple[int, int]] = []
    at = said.find(part)
    while at >= 0:
        found.append((at, at + len(part)))
        at = said.find(part, at + 1)
    return found


def _request_refusal(
    said: str, value: str, request: Sequence[tuple[int, int]], trigger: Trigger
) -> str | None:
    if not request:
        return "request_unknown" if trigger == "start" else None
    places = _spans(said, value)
    inside = all(any(s < r_end and r_start < e for r_start, r_end in request) for s, e in places)
    return "request_words" if places and inside else None


def _matches(pattern: str, value: str) -> bool:
    try:
        return re.fullmatch(pattern, value) is not None
    except re.error:
        return False


def normalised(text: str) -> str:
    return " ".join(text.casefold().split())


def with_menus(
    workflow: WorkflowMap, menus: Sequence[VisitedMenu], pending: str | None
) -> tuple[WorkflowMap, frozenset[str]]:
    """The shaped map with the menus the run already asked that a jump may
    land on (`WorkflowMap.jump_target`), each as it was asked (options from data included:
    the customer saw them); and the keys of those menus."""
    questions = list(workflow.questions)
    keys: set[str] = set()
    for menu in menus:
        if menu.key == pending or not workflow.jump_target(menu.key):
            continue
        keys.add(menu.key)
        if any(q.key == menu.key for q in questions):
            continue
        asked = menu.question
        questions.append(
            MapQuestion(
                key=menu.key,
                graph=GraphRef(menu.graph_id, menu.graph_version),
                node_id=menu.node_id,
                node_type=asked.node_type,
                prompt=" ".join(asked.prompt.text.split())[:MAX_PROMPT],
                options=tuple(MapOption(id=o.id, label=o.label) for o in asked.options),
                branch=True,
            )
        )
    return replace(workflow, questions=tuple(questions)), frozenset(keys)


class WorkflowMaps:
    """The map of a root graph with its pinned subgraphs, from the registry, cached."""

    def __init__(
        self,
        graphs: GraphRegistry,
        *,
        label: LabelRenderer | None = None,
    ) -> None:
        self._graphs = graphs
        self._label = label
        self._cache = WorkflowMapCache()

    def of(self, ref: str) -> WorkflowMap | None:
        root = self._graphs.get(ref)
        if root is None:
            return None
        return self._cache.get(root, self._subgraphs(root), label=self._label)

    def _subgraphs(self, root: CompiledGraph) -> dict[GraphRef, CompiledGraph]:
        found: dict[GraphRef, CompiledGraph] = {}
        pending = list(root.subgraph_refs())
        while pending:
            ref = pending.pop()
            if ref in found:
                continue
            graph = self._graphs.get(ref)
            if graph is None:
                continue
            found[ref] = graph
            pending.extend(graph.subgraph_refs())
        return found
