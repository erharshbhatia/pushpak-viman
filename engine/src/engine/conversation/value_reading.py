"""The value reading: which value a workflow reads from the message
a customer's message gives, read as a closed choice.

The inputs are the workflow map's `values` (`graph.analysis.question_map`): `CUSTOMER` slots
a `SET` reads from the message, each with a pattern. Code scans the message for candidates
(`candidates`: a run of at most `MAX_WINDOW` adjacent words whose text, as written or with
separators removed, fully matches an input's pattern); with none, no model is called. One
small model call (`engine.values@1`) picks, per candidate, the one input among those it fits
that the customer means it as, or none, or unclear. Code decides (`decided`): the quote is in
the message, the input is one the candidate fits, the value matches the input's pattern
again, and an input given two different values keeps neither; none and unclear keep nothing.
Kept values are stored as placed answers (`<graph id>/<node id>#<slot>`) and used once by the
`SET` only when its own expression yields nothing (`engine.nodes.set`). One attempt on the
reading's first model within the start limit; on any failure nothing is kept: today.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from engine.conversation.reader import ReadingBudget, run_chain
from engine.conversation.value_prompt import INSTRUCTIONS, VALUES_PROMPT_VERSION
from engine.domain.clock import Clock
from engine.expr.functions import mask
from engine.graph.analysis.question_map import MapQuestion
from engine.models.port import (
    AgentBudget,
    AgentRequest,
    AgentRunner,
    ModelCallScope,
    ModelPurpose,
)
from engine.models.tiers import ModelChain, Tier, TierConfig

MAX_WINDOW = 4
"""The most adjacent words one candidate spans."""
MAX_CANDIDATES = 8
SEPARATORS = re.compile(r"[\s\-]+")
WORD = re.compile(r"\S+")
NONE = "none"
UNCLEAR = "unclear"
MASK_KEEP = 4
"""Characters of a personal value shown when it is stated to the customer."""


@dataclass(frozen=True, slots=True)
class ValueInput:
    """One slot the message may give a value for (every map entry for it)."""

    name: str
    keys: tuple[str, ...]
    slot_type: str
    pattern: str
    describe: str | None = None
    pii: bool = False


@dataclass(frozen=True, slots=True)
class Candidate:
    id: str
    start: int
    end: int
    words: str
    """The message's text over the span, as written."""
    value: str
    """The span as written, or with separators removed: the form that fits."""
    inputs: tuple[ValueInput, ...]
    values: tuple[str, ...] = ()
    """Per input (same order), the value it takes: the longest span inside this one that fits
    that input (as written or with separators removed). Empty: `value` for every input."""

    def value_for(self, chosen: ValueInput) -> str:
        if self.values and chosen in self.inputs:
            return self.values[self.inputs.index(chosen)]
        return self.value


def value_inputs(entries: Sequence[MapQuestion]) -> tuple[ValueInput, ...]:
    """The map's value entries grouped by slot (one input per slot; an entry whose pattern
    differs from the slot's first is left out: one slot, one form)."""
    found: dict[str, ValueInput] = {}
    for entry in entries:
        if entry.slot_pattern is None:
            continue
        held = found.get(entry.slot)
        if held is None:
            found[entry.slot] = ValueInput(
                name=entry.slot,
                keys=(entry.key,),
                slot_type=entry.slot_type or "string",
                pattern=entry.slot_pattern,
                describe=entry.describe,
                pii=entry.pii,
            )
        elif held.pattern == entry.slot_pattern and entry.key not in held.keys:
            found[entry.slot] = ValueInput(
                name=held.name,
                keys=(*held.keys, entry.key),
                slot_type=held.slot_type,
                pattern=held.pattern,
                describe=held.describe,
                pii=held.pii,
            )
    return tuple(found.values())


def _fits(pattern: str, value: str) -> bool:
    try:
        return re.fullmatch(pattern, value) is not None
    except re.error:
        return False


def _words(text: str) -> list[tuple[int, int]]:
    """Each word's span with punctuation at its edges left out."""
    spans: list[tuple[int, int]] = []
    for match in WORD.finditer(text):
        start, end = match.span()
        while start < end and not text[start].isalnum():
            start += 1
        while end > start and not text[end - 1].isalnum():
            end -= 1
        if start < end:
            spans.append((start, end))
    return spans


def candidates(text: str, inputs: Sequence[ValueInput]) -> tuple[Candidate, ...]:
    """Spans of the message that fit an input's pattern (pure, no model). Where spans are
    nested, the longest that fits any input is the candidate and the smaller ones inside it
    are dropped; an input only a smaller one fits is still offered on the
    longest, with the smaller span's value, so a number with a prefix keeps its own form."""
    words = _words(text)
    windows: list[tuple[int, int, str, str, tuple[ValueInput, ...]]] = []
    for size in range(MAX_WINDOW, 0, -1):
        for first in range(len(words) - size + 1):
            start, end = words[first][0], words[first + size - 1][1]
            written = text[start:end]
            for value in dict.fromkeys((written, SEPARATORS.sub("", written))):
                fitting = tuple(i for i in inputs if _fits(i.pattern, value))
                if fitting:
                    windows.append((start, end, written, value, fitting))
                    break
    kept: list[tuple[int, int, str, dict[ValueInput, str]]] = []
    for start, end, written, value, fitting in windows:  # longest first
        outer = next((k for k in kept if k[0] <= start and end <= k[1]), None)
        if outer is None:
            kept.append((start, end, written, dict.fromkeys(fitting, value)))
            continue
        for found in fitting:
            outer[3].setdefault(found, value)
    kept.sort(key=lambda k: k[0])
    return tuple(
        Candidate(
            f"c{n}",
            start,
            end,
            written,
            next(iter(per_input.values())),
            tuple(per_input),
            tuple(per_input.values()),
        )
        for n, (start, end, written, per_input) in enumerate(kept[:MAX_CANDIDATES], start=1)
    )


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ValueAnswer(_Strict):
    candidate: str = Field(description="The id of a listed candidate.")
    input: str = Field(
        description="The name of one input listed for the candidate, or none, or unclear."
    )
    quote: str = Field(description="The exact words of the message that show it.")


class ValueReading(_Strict):
    answers: list[ValueAnswer] = Field(default_factory=list, max_length=MAX_CANDIDATES)


@dataclass(frozen=True, slots=True)
class KeptValue:
    input: ValueInput
    value: str

    @property
    def label(self) -> str:
        """What was used, for logs, the audit and the start acknowledgement: always masked
        (a value the customer typed never reaches a log)."""
        return str(mask(self.value, MASK_KEEP))


def decided(
    text: str, found: Sequence[Candidate], reading: ValueReading
) -> tuple[list[KeptValue], list[str]]:
    """The values code keeps, and `<candidate>:<reason>` for each answer it drops."""
    said = _normalised(text)
    by_id = {c.id: c for c in found}
    answered: set[str] = set()
    picked: dict[str, list[KeptValue]] = {}
    dropped: list[str] = []
    for answer in reading.answers:
        candidate = by_id.get(answer.candidate)
        reason: str | None = None
        inputs = candidate.inputs if candidate is not None else ()
        chosen = next((i for i in inputs if i.name == answer.input.strip()), None)
        if candidate is None:
            reason = "unknown"
        elif candidate.id in answered:
            reason = "duplicate"
        elif answer.input.strip().casefold() in (NONE, UNCLEAR):
            reason = answer.input.strip().casefold()
        elif chosen is None:
            reason = "unfit"
        elif not (quote := _normalised(answer.quote)) or quote not in said:
            reason = "quote"
        elif not _fits(chosen.pattern, candidate.value_for(chosen)):
            reason = "pattern"
        if candidate is not None:
            answered.add(candidate.id)
        if reason is not None or chosen is None or candidate is None:
            dropped.append(f"{answer.candidate}:{reason}")
            continue
        picked.setdefault(chosen.name, []).append(KeptValue(chosen, candidate.value_for(chosen)))
    kept: list[KeptValue] = []
    for name, values in picked.items():
        if len({v.value for v in values}) > 1:
            dropped.append(f"{name}:conflict")
            continue
        kept.append(values[0])
    return kept, dropped


def _normalised(text: str) -> str:
    return " ".join(text.casefold().split())


def render_input(text: str, found: Sequence[Candidate]) -> str:
    """The model's input: the message and, per candidate, only the inputs it fits."""
    return json.dumps(
        {
            "message": text,
            "candidates": [
                {
                    "id": c.id,
                    "words": c.words,
                    "fits": [
                        {
                            "name": i.name,
                            "type": i.slot_type,
                            **({"holds": i.describe} if i.describe else {}),
                        }
                        for i in c.inputs
                    ],
                }
                for c in found
            ],
        },
        ensure_ascii=False,
        indent=1,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class ValueRequest:
    tenant_id: str
    conversation_id: UUID
    turn_id: UUID
    text: str
    candidates: tuple[Candidate, ...]
    timeout_s: float


@dataclass(frozen=True, slots=True, kw_only=True)
class ValuesRead:
    reading: ValueReading | None
    """None: no model answered in time (nothing is kept)."""
    ms: int
    failure: str | None = None


class ValueReader(Protocol):
    async def read(self, request: ValueRequest) -> ValuesRead: ...


MAX_MODEL_CALLS = 2
"""One `submit_result`, plus one corrected call after a schema error (as placement)."""


class ModelValueReader:
    """Implements `ValueReader`: one attempt on the reading's first model."""

    def __init__(self, runner: AgentRunner, *, chain: ModelChain, clock: Clock) -> None:
        if not chain:
            raise ValueError("the value reading needs a model")
        self._runner = runner
        self._chain = chain[:1]
        self._clock = clock

    async def read(self, request: ValueRequest) -> ValuesRead:
        scope = ModelCallScope(
            tenant_id=request.tenant_id,
            purpose=ModelPurpose.VALUES,
            prompt_ref=VALUES_PROMPT_VERSION,
            conversation_id=request.conversation_id,
            turn_id=request.turn_id,
        )
        model_input = render_input(request.text, request.candidates)

        def ask(model: TierConfig, cap: float) -> AgentRequest[ValueReading]:
            return AgentRequest(
                tier=Tier.BINDING,
                model=model,
                output_schema=ValueReading,
                instructions=INSTRUCTIONS,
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
            event="value_reading",
        )
        ms = sum(a.ms for a in attempts)
        failure = next((a.failure.value for a in attempts if a.failure is not None), None)
        return ValuesRead(reading=value, ms=ms, failure=failure if value is None else None)


class NoValueReader:
    """Implements `ValueReader`: reads nothing (tests that do not exercise it)."""

    async def read(self, request: ValueRequest) -> ValuesRead:
        return ValuesRead(reading=None, ms=0)
