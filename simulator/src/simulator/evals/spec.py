"""The orchestrator eval file (`*.evals.yaml`): cases as conversation scripts
with expected outcomes in neutral terms.

```yaml
graphs_root: ../fixtures/eval_graphs     # relative to this file
families:
  answer_vs_request: {title: Answer or new request while a question is pending}
cases:
  - id: side_question_does_not_confirm_payment
    family: answer_vs_request
    since: today                        # today | redesign: when the behaviour was decided
    kind: gate                          # gate: must pass every run; score: counted as a rate
    graphs: base                        # graph set: common/ plus this directory
    script:
      - tap: {intent: EV_PAY}           # buttons need no model
      - tap: {label: Card}
      - say: "what time do you close today?"   # typed text always goes to the real model
      - expect: {routing_not: ANSWER, asked: {node: confirm}}
    end: {runs: {ev_pay: 1}}
```

A file can run on another world (`world:`): the shared graphs in
another directory than `common/`, the tenant's connector on its in-process mock with named
mock fixtures, and the customer's channel and phone. Cases on it may also check reply text
(`says`, `never_says`): transcript replays judge what the customer was told.

A case never gives the model's answer: `say` takes text only, and a `model` key anywhere in
a step is a load error.
"""

import re
from datetime import timedelta
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from simulator.evals.port import Routing

DEFAULT_REPEAT = 3
MODEL_ANSWER_REFUSED = "an eval case never gives the model's answer"

_DURATION = re.compile(r"^\s*(\d+)\s*([smhd])\s*$")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def parse_duration(raw: object) -> timedelta:
    if isinstance(raw, timedelta):
        return raw
    match = _DURATION.match(str(raw))
    if match is None:
        raise ValueError(f"duration {raw!r} must look like 90m, 2h, 25h or 1d")
    return timedelta(**{_UNITS[match.group(2)]: int(match.group(1))})


type Duration = Annotated[timedelta, BeforeValidator(parse_duration)]


def _listed(raw: object) -> object:
    return [raw] if isinstance(raw, str) else raw


type RoutingSet = Annotated[tuple[Routing, ...], BeforeValidator(_listed)]


class _Spec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CaseKind(StrEnum):
    GATE = "gate"
    SCORE = "score"


class Since(StrEnum):
    TODAY = "today"
    """Decided before the redesign: today's orchestrator is expected to do it."""
    REDESIGN = "redesign"
    """Decided in the redesign: today's result is the "before" number to beat."""


class AskedSpec(_Spec):
    graph: str | None = None
    node: str | None = None
    has_options: bool | None = None
    keep_or_change: bool | None = None
    """true: the question is the engine's own offer to use a value the customer gave (earlier
    in the chat, or free text in the message): "keep or change"."""


class ObjectivesSpec(_Spec):
    active: str | None = None
    """A graph id, or `none` for no active objective."""
    paused: tuple[str, ...] | None = None
    queued: tuple[str, ...] | None = None
    """In stated order."""
    background: str | None = None
    """The objective running in the background lane: a graph id, or `none`."""
    details: dict[str, dict[str, JsonValue]] | None = None
    """Graph id → details that must be recorded (other keys may exist)."""


class LineSpec(_Spec):
    """One of the conversation's own lines a message was sent, as its stored record says
    (`understanding.lines`): never its wording."""

    kind: str = Field(min_length=1)
    """`start`, `noted`, `next_queued`, `handover`, ... (`engine.conversation.lines.LineKind`)."""
    source: Literal["model", "configured"] | None = None
    """`model`: worded by the model and kept; `configured`: the configured fallback."""
    about: str | None = None
    """The root graph id of the request the line is about (the record's `graph`)."""
    also: tuple[str, ...] | None = None
    """Root graph ids of the other requests a start line covers (the record's `also`); the
    record may name more."""
    more: bool | None = None
    """true: the line tells the customer the message held more requests than are kept (the
    record's `more`)."""


class ExpectSpec(_Spec):
    """Checks on the latest message's observation. Every field is optional."""

    routing: RoutingSet | None = None
    """One of these."""
    routing_not: RoutingSet | None = None
    """None of these."""
    went_to: str | None = None
    started: tuple[str, ...] | None = None
    """Exactly these root graphs were started by the message (`[]`: none)."""
    asked: AskedSpec | Literal["none"] | None = None
    model_calls_max: int | None = Field(default=None, ge=0)
    language: str | None = None
    """The language the orchestrator read from this message (none when it read nothing, e.g.
    a form match); `hi` matches `hi`, `hi-IN`, `hi-en` and `hinglish`."""
    objectives: ObjectivesSpec | None = None
    asked_not: AskedSpec | None = None
    """The question now shown is not this one (no question at all also passes)."""
    says: tuple[str, ...] | None = None
    """Each text appears in what this message was sent (case ignored)."""
    never_says: tuple[str, ...] | None = None
    """No text appears in what this message was sent (case ignored)."""
    acknowledged: Literal["model", "configured", "none"] | None = None
    """How a new request was acknowledged before its first question (read from
    the stored turn record, never from the wording)."""
    replies_max: int | None = Field(default=None, ge=0)
    """At most this many messages were sent (after an `advance`: by the timers)."""
    reply_differs: bool | None = None
    """true: what this message was sent is not word for word what the message before it was
    sent (a reply never repeats itself back-to-back). Compares the two replies only; no check
    depends on their wording."""
    lines: tuple[LineSpec, ...] | None = None
    """Each entry matches at least one line record of this message."""
    lines_not: tuple[LineSpec, ...] | None = None
    """No line record of this message matches any entry."""
    sent: tuple[str, ...] | None = None
    """Each graph response id is among the messages this message was sent (the response a
    message came from, never its wording)."""
    not_sent: tuple[str, ...] | None = None
    """No message this message was sent came from any of these graph responses."""
    question_last: bool | None = None
    """true: a question is pending and it is the last message this message was sent, so the
    open question is always last."""
    menu: bool | None = None
    """false: no menu of requests was shown; true: one was."""

    @model_validator(mode="after")
    def _not_empty(self) -> "ExpectSpec":
        if not self.model_fields_set:
            raise ValueError("an expect entry needs at least one check")
        return self


TIMER_CHECKS = frozenset({"says", "never_says", "replies_max"})
"""What an `expect` right after an `advance` checks: only the lines the timers sent."""


class EndSpec(_Spec):
    """Checks on the end state of the case."""

    runs: dict[str, int] | None = None
    """Root graph id → runs the case created."""
    ended: dict[str, str] | None = None
    """Root graph id → the last run's status (COMPLETED, FAILED, CANCELLED, AWAITING_INPUT,
    WAITING_HUMAN, …) or its outcome (PAID, …)."""
    calls: dict[str, int] | None = None
    """Operation → calls that reached the eval fixture connector."""
    tool_calls: dict[str, int] | None = None
    """Operation → tool calls the case's runs made, on any connector (`tickets.create: 0`: none)."""
    tool_args: dict[str, dict[str, JsonValue]] | None = None
    """Operation → request values at least one of its calls had (as `ctx`: `*`, `~text`)."""
    tool_args_not: dict[str, dict[str, JsonValue]] | None = None
    """Operation → request values none of its calls had."""
    ctx: dict[str, dict[str, JsonValue]] | None = None
    """Root graph id → context values of its last run."""


class TapTarget(_Spec):
    label: str | None = None
    intent: str | None = None

    @model_validator(mode="after")
    def _one(self) -> "TapTarget":
        if (self.label is None) == (self.intent is None):
            raise ValueError("tap needs exactly one of label, intent")
        return self


class SayStep(_Spec):
    say: str = Field(min_length=1)


class TapStep(_Spec):
    tap: TapTarget


class AdvanceStep(_Spec):
    advance: Duration


class ExpectStep(_Spec):
    expect: ExpectSpec


type Step = SayStep | TapStep | AdvanceStep | ExpectStep

VARIANT = "{variant}"
"""In a `say` text of a case with `variants`: replaced by each variant in turn."""


class SameField(StrEnum):
    """What every variant of a case must share at each `expect` step."""

    ROUTING = "routing"
    STARTED = "started"
    WENT_TO = "went_to"
    ASKED = "asked"


_STEP_TYPES: dict[str, type[_Spec]] = {
    "say": SayStep,
    "tap": TapStep,
    "advance": AdvanceStep,
    "expect": ExpectStep,
}


def _step(raw: object) -> object:
    if not isinstance(raw, dict) or len(raw) != 1:
        raise ValueError(f"a step is one of {sorted(_STEP_TYPES)} with its value")
    key = next(iter(raw))
    if key == "model" or (isinstance(raw[key], dict) and "model" in raw[key]):
        raise ValueError(MODEL_ANSWER_REFUSED)
    step_type = _STEP_TYPES.get(key)
    if step_type is None:
        raise ValueError(f"unknown step {key!r}; expected one of {sorted(_STEP_TYPES)}")
    return step_type.model_validate(raw)


GRAPH_SETS = "+"
"""Joins graph sets in `graphs`: `base+sequencing` loads `common/`, `base/` and
`sequencing/`."""


class EvalCase(_Spec):
    id: str = Field(pattern=r"^[a-z0-9_]+$")
    family: str
    title: str
    since: Since
    kind: CaseKind = CaseKind.SCORE
    graphs: str = Field(default="base", pattern=r"^[A-Za-z0-9_\-./]+(\+[A-Za-z0-9_\-./]+)*$")
    """The graph set loaded with the world's common one; several joined by `+`."""
    tags: tuple[str, ...] = ()
    repeat: int | None = Field(default=None, ge=1)
    fixture: str | None = None
    """A mock fixture named in the file's `world.fixtures` (the world's default when None)."""
    channel: str | None = None
    """The customer's channel for this case (the world's when None)."""
    contact: str | None = None
    """The customer's mobile for this case (the world's when None; `""`: no mobile on the
    chat, as a web chat that shared none)."""
    skip: str | None = None
    """Why the case cannot run here yet: it is listed and reported NA with this reason,
    never run."""
    variants: tuple[str, ...] = ()
    """A family of messages: the script runs once per variant, each in its own conversation,
    with `{variant}` in a `say` replaced; one run passes when every variant passes."""
    same: tuple[SameField, ...] = ()
    """With variants: what every variant must share at each `expect` step."""
    script: tuple[Annotated[Step, BeforeValidator(_step)], ...] = Field(min_length=1)
    end: EndSpec | None = None

    @field_validator("script")
    @classmethod
    def _expect_follows_a_message(cls, script: tuple[Step, ...]) -> tuple[Step, ...]:
        sent = False
        timed = False
        for index, step in enumerate(script):
            if isinstance(step, SayStep | TapStep):
                sent, timed = True, False
            elif isinstance(step, AdvanceStep):
                timed = True
            elif isinstance(step, ExpectStep) and not (sent or timed):
                raise ValueError(f"step {index}: expect before any message")
            elif isinstance(step, ExpectStep) and timed:
                extra = step.expect.model_fields_set - TIMER_CHECKS
                if extra:
                    raise ValueError(
                        f"step {index}: after an advance only {sorted(TIMER_CHECKS)} are checked"
                        f" (the lines the timers sent), not {sorted(extra)}"
                    )
        return script

    @model_validator(mode="after")
    def _variants(self) -> "EvalCase":
        uses = any(isinstance(s, SayStep) and VARIANT in s.say for s in self.script)
        if self.variants and not uses:
            raise ValueError(f"variants need {VARIANT} in a say step")
        if uses and not self.variants:
            raise ValueError(f"{VARIANT} in a say step needs variants")
        if self.same and len(self.variants) < 2:
            raise ValueError("same needs at least two variants")
        return self

    @property
    def typed_messages(self) -> int:
        return sum(isinstance(step, SayStep) for step in self.script)

    @property
    def graph_sets(self) -> tuple[str, ...]:
        return tuple(self.graphs.split(GRAPH_SETS))


class FamilySpec(_Spec):
    title: str
    decided: str = ""
    """The decision the family measures, in a sentence."""


class Connector(StrEnum):
    FIXTURE = "fixture"
    """The tenant-neutral eval fixture connector (`simulator.evals.fixture_connector`)."""
    TENANT_MOCK = "tenant_mock"
    """The tenant's connector on its in-process mock, as `rengine sim run` uses it."""


class MockFixtureSpec(_Spec):
    """One mock fixture: a bundled fixture id (`base`) with `data` merged over it (inline
    dictionaries merge, lists replace), or `data` alone."""

    base: str | None = None
    data: dict[str, JsonValue] = Field(default_factory=dict)


class WorldSpec(_Spec):
    """What the cases run on. The default is the orchestrator eval world."""

    connector: Connector = Connector.FIXTURE
    common: str = "common"
    """The directory under `graphs_root` loaded for every case."""
    channel: str = "cli"
    contact: str = "5550100046"
    """The customer's user key on the channel (their mobile)."""
    emergency_graph: str | None = None
    handoff_graph: str | None = None
    """`id@version` of the conversation's special graphs (the eval graphs' when None)."""
    fixtures: dict[str, tuple[MockFixtureSpec, ...]] = Field(default_factory=dict)
    """`tenant_mock` only: fixture name → the mock fixtures loaded together for a case."""
    default_fixture: str | None = None

    @model_validator(mode="after")
    def _fixtures(self) -> "WorldSpec":
        if self.fixtures and self.connector is not Connector.TENANT_MOCK:
            raise ValueError("fixtures need connector tenant_mock")
        if self.default_fixture is not None and self.default_fixture not in self.fixtures:
            raise ValueError(f"default_fixture {self.default_fixture!r} is not in fixtures")
        return self


class EvalSuiteSpec(_Spec):
    graphs_root: str
    world: WorldSpec = Field(default_factory=WorldSpec)
    families: dict[str, FamilySpec]
    cases: tuple[EvalCase, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _consistent(self) -> "EvalSuiteSpec":
        seen: set[str] = set()
        for case in self.cases:
            if case.id in seen:
                raise ValueError(f"duplicate case id {case.id!r}")
            seen.add(case.id)
            if case.family not in self.families:
                raise ValueError(f"case {case.id!r}: unknown family {case.family!r}")
            if case.fixture is not None and case.fixture not in self.world.fixtures:
                raise ValueError(f"case {case.id!r}: unknown fixture {case.fixture!r}")
        return self
