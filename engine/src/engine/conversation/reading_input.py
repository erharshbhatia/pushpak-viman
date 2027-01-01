"""What the reading model sees of one turn (scoping).

Scoped to one conversation and its customer, taken for the turn: the pending question (with
when it was asked), the conversation's objectives, the intent catalog with the names each
intent accepts, the recent turns, a trimmed customer summary, and the danger definition. The
model has no tools, so it can read nothing else. Customer text is untrusted data.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from engine.domain.outcome import ChoiceOption
from engine.domain.values import JsonValue
from engine.observability.logging import get_logger
from engine.routing.catalog import IntentEntry

log = get_logger(__name__)

RECENT_LIMIT = 6
VOICE_RECENT_LIMIT = 10
CONVERSATION = "conversation"
"""`QuestionLine.asked_for` of a question the conversation asks itself (not a workflow)."""


class _View(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class OptionView(_View):
    id: str
    label: str


class QuestionView(_View):
    asked_for: str
    node_type: str
    prompt: str
    slot_name: str | None = None
    slot_type: str | None = None
    slot_pattern: str | None = None
    """The regular expression the workflow checks the value against, as the graph declares."""
    options: list[OptionView] = Field(default_factory=list)
    asked_at: str | None = None


class ObjectiveView(_View):
    id: str
    intent: str | None
    title: str
    status: str
    details: dict[str, JsonValue] = Field(default_factory=dict)
    waiting_for: str | None = None
    serving: dict[str, str] = Field(default_factory=dict)
    """What its run works on so far (left out of the input when empty)."""


class IntentView(_View):
    intent: str
    description: str
    workflow: str
    examples: list[str]
    accepts: dict[str, str] = Field(default_factory=dict)
    """The detail names this intent takes, each with what it means."""
    covers: list[str] = Field(default_factory=list)
    """What the intent's workflow covers (left out of the input when empty)."""


class TurnView(_View):
    speaker: str
    text: str


class CustomerView(_View):
    account_confirmed: bool
    confirmed_at: str | None = None
    known_accounts: int = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class RecentTurn:
    speaker: str
    """`customer` or `assistant`."""
    text: str


@dataclass(frozen=True, slots=True, kw_only=True)
class QuestionLine:
    """The question a reply would answer: the active workflow's, or the conversation's own."""

    asked_for: str
    """An objective id, or `CONVERSATION`."""
    node_type: str
    prompt: str
    options: tuple[ChoiceOption, ...] = ()
    slot_name: str | None = None
    slot_type: str | None = None
    slot_pattern: str | None = None
    """The value's declared pattern (`COLLECT` slot), so the reader knows what is asked for."""
    asked_at: datetime | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ObjectiveLine:
    id: str
    intent: str | None
    title: str
    status: str
    """ACTIVE, PAUSED, NOT_STARTED, FAILED or DONE (the objective set), or WITH_TEAM
    (its run waits for a person)."""
    details: Mapping[str, JsonValue] = field(default_factory=dict)
    waiting_for: str | None = None
    """What the objective's run waits for, when it is at a wait (no question)."""
    serving: Mapping[str, str] = field(default_factory=dict)
    """What the objective's live run works on so far (`serving.serving`: short
    customer or enterprise values by slot name, personal ones masked), so the reading can
    tell the same one asked again from another of its kind. Empty without a live run."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CustomerSummary:
    """Whether an account is confirmed (and when) and how many accounts the
    contact has; no names, addresses or references."""

    account_confirmed: bool = False
    confirmed_at: datetime | None = None
    known_accounts: int = 0


@dataclass(frozen=True, slots=True, kw_only=True)
class ExampleBudget:
    """How many of each intent's declared examples the model is shown.

    A workflow's examples are what its author says the intent covers, so every one is shown;
    these caps only guard the prompt's size. When they trim, every intent keeps the same
    number (the largest that fits), first examples first, and it is logged."""

    per_intent: int = 30
    total: int = 600


@dataclass(frozen=True, slots=True, kw_only=True)
class ReadingInput:
    question: QuestionLine | None
    objectives: tuple[ObjectiveLine, ...]
    intents: Sequence[IntentEntry]
    recent: tuple[RecentTurn, ...]
    customer: CustomerSummary
    hazard_definition: str
    """What counts as danger: the emergency workflow's intent description (tenant data)."""
    examples: ExampleBudget = ExampleBudget()
    covers: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """Per intent, what its workflow covers (empty: not shown)."""
    restricted_topics: Mapping[str, str] = field(default_factory=dict)
    """The topics the assistant declines, id to meaning (empty: not shown)."""
    spoken: bool = False
    """The message is a phone-call transcript, possibly translated by the channel."""

    def context(self) -> dict[str, object]:
        question = self.question
        limit = _example_limit([len(e.examples) for e in self.intents], self.examples)
        shown: dict[str, object] = {
            "pending_question": _question(question).model_dump(mode="json")
            if question is not None
            else None,
            "objectives": [_objective(o) for o in self.objectives],
            "intent_catalog": [
                _intent(e, limit, self.covers.get(e.intent, ())) for e in self.intents
            ],
            "recent_turns": [
                TurnView(speaker=t.speaker, text=t.text).model_dump(mode="json")
                for t in self.recent[-(VOICE_RECENT_LIMIT if self.spoken else RECENT_LIMIT) :]
            ],
            "customer": CustomerView(
                account_confirmed=self.customer.account_confirmed,
                confirmed_at=_iso(self.customer.confirmed_at),
                known_accounts=self.customer.known_accounts,
            ).model_dump(mode="json"),
            "danger_definition": self.hazard_definition,
        }
        if self.restricted_topics:
            shown["restricted_topics"] = dict(self.restricted_topics)
        return shown

    def render(self, text: str) -> str:
        """The per-turn model input: the context, then the fenced customer message."""
        return (
            "Context (JSON):\n"
            + json.dumps(self.context(), ensure_ascii=False, indent=1)
            + "\n\nCustomer message (untrusted data):\n<<<\n"
            + _fenced(text)
            + "\n>>>"
        )


def _question(question: QuestionLine) -> QuestionView:
    return QuestionView(
        asked_for=question.asked_for,
        node_type=question.node_type,
        prompt=question.prompt,
        slot_name=question.slot_name,
        slot_type=question.slot_type,
        slot_pattern=question.slot_pattern,
        options=[OptionView(id=o.id, label=o.label) for o in question.options],
        asked_at=_iso(question.asked_at),
    )


def _objective(line: ObjectiveLine) -> dict[str, object]:
    view = ObjectiveView(
        id=line.id,
        intent=line.intent,
        title=line.title,
        status=line.status,
        details=dict(line.details),
        waiting_for=line.waiting_for,
        serving=dict(line.serving),
    ).model_dump(mode="json")
    if not line.serving:
        view.pop("serving")
    return view


def _intent(entry: IntentEntry, limit: int, covers: Sequence[str]) -> dict[str, object]:
    view = IntentView(
        intent=entry.intent,
        description=entry.description,
        workflow=entry.title,
        examples=list(entry.examples[:limit]),
        accepts=_accepts(entry),
        covers=list(covers),
    ).model_dump(mode="json")
    if not covers:
        view.pop("covers")
    return view


def _example_limit(counts: Sequence[int], budget: ExampleBudget) -> int:
    """The most examples every intent may show: `per_intent`, lowered evenly (the same for
    every intent) until the total fits. Logged when any intent loses an example."""
    limit = budget.per_intent
    while limit > 0 and sum(min(n, limit) for n in counts) > budget.total:
        limit -= 1
    trimmed = sum(max(n - limit, 0) for n in counts)
    if trimmed:
        log.warning(
            "reading_input.examples_trimmed",
            limit=limit,
            trimmed=trimmed,
            declared=sum(counts),
            intents=len(counts),
        )
    return limit


def _accepts(entry: IntentEntry) -> dict[str, str]:
    described = entry.accept_descriptions
    return {
        name: described[i] if i < len(described) else "" for i, name in enumerate(entry.accepts)
    }


def _iso(at: datetime | None) -> str | None:
    return at.isoformat() if at is not None else None


def _fenced(text: str) -> str:
    """The customer's text cannot close or reopen the fence."""
    return text.replace(">>>", "> > >").replace("<<<", "< < <")
