"""`ModelLinePhraser`: the conversation's own lines worded by a model, checked by code.

The reading's first model (the `binding` tier, as the placement reading), then its second one
when the first fails or runs late, within `timeout_s` together, purpose
`PHRASING`; every line of the request in one call. Code keeps a model line only when it passes
every check (`line_problems`); otherwise that line is its configured fallback. A failed or late
call gives every fallback. The model is not the `LLM_PHRASED` reasoning tier: a first line
cannot wait that long.
"""

import json

from pydantic import BaseModel, ConfigDict, Field

from engine.conversation.lines import (
    QUESTIONS,
    LineAsk,
    LineRecord,
    LineRequest,
    Worded,
    configured,
    line_record,
    names_in,
    refused_names,
)
from engine.conversation.lines_prompt import LINES_INSTRUCTIONS, LINES_PROMPT_VERSION
from engine.conversation.reader import ReadingBudget, run_chain
from engine.domain.clock import Clock
from engine.models.port import (
    AgentBudget,
    AgentRequest,
    AgentRunner,
    ModelCallScope,
    ModelPurpose,
)
from engine.models.tiers import ModelChain, Tier, TierConfig
from engine.observability.logging import get_logger
from engine.response.evidence import EvidenceBundle
from engine.response.tone import TONE_SUFFIX, tone_section
from engine.response.validator import ResponseValidator

log = get_logger(__name__)

MAX_LINE_CHARS = 160
MAX_COVERING_CHARS = 280
"""A line that also covers the requests kept for after, or says the customer can ask for the
rest (`LineAsk.also`, `LineAsk.more`). Measured on the binding model
(12 runs each): one kept request 120-135 characters; two kept requests and the
"ask for the rest" clause 185-234, once 283; at 240 the limit refused 1 to 5 lines in 12."""
MAX_LINES = 8
MAX_MODEL_CALLS = 2
"""One `submit_result`, plus one corrected call after a schema error (as the placement)."""
MAX_MODELS = 2
"""The reading chain's first model, then its second when the first fails."""
MIN_ATTEMPT_S = 0.3
"""No model is tried with less time than this left."""


class WordedLines(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    lines: list[str] = Field(max_length=MAX_LINES, description="One line per item, in order.")


class ModelLinePhraser:
    """Implements `engine.conversation.lines.LinePhraser`."""

    def __init__(
        self,
        runner: AgentRunner,
        *,
        chain: ModelChain,
        clock: Clock,
        validator: ResponseValidator,
        primary_attempt_s: float | None = None,
    ) -> None:
        """`primary_attempt_s`: the most the first model may take when a second one follows
        (None: the whole limit); the second gets what is left of the line's limit."""
        if not chain:
            raise ValueError("wording lines needs a model")
        self._runner = runner
        self._chain = chain[:MAX_MODELS]
        self._clock = clock
        self._validator = validator
        self._primary_attempt_s = primary_attempt_s

    async def word(self, request: LineRequest) -> Worded:
        if not request.lines:
            return Worded(texts=(), records=())
        if len(request.lines) > MAX_LINES:
            return configured(request, failure="TOO_MANY")
        scope = ModelCallScope(
            tenant_id=request.tenant_id,
            purpose=ModelPurpose.PHRASING,
            prompt_ref=LINES_PROMPT_VERSION + (TONE_SUFFIX if request.tone else ""),
            conversation_id=request.conversation_id,
            turn_id=request.turn_id,
        )
        model_input = render_input(request.message, request.lines)
        instructions = LINES_INSTRUCTIONS + tone_section(request.tone)

        def ask(model: TierConfig, cap: float) -> AgentRequest[WordedLines]:
            return AgentRequest(
                tier=Tier.BINDING,
                model=model,
                output_schema=WordedLines,
                instructions=instructions,
                input=model_input,
                budget=AgentBudget(
                    max_tool_calls=0, max_model_calls=MAX_MODEL_CALLS, timeout_s=cap
                ),
                scope=scope,
            )

        timeout = request.timeout_s
        primary = timeout
        if len(self._chain) > 1 and self._primary_attempt_s is not None:
            primary = min(self._primary_attempt_s, timeout)
        value, attempts = await run_chain(
            self._runner,
            self._chain,
            ask,
            budget=ReadingBudget(
                timeout_s=timeout,
                primary_attempt_s=primary,
                min_attempt_s=min(MIN_ATTEMPT_S, timeout),
                max_model_calls=MAX_MODEL_CALLS,
            ),
            clock=self._clock,
            event="lines",
        )
        ms = sum(a.ms for a in attempts)
        if value is None or len(value.lines) != len(request.lines):
            failure = next(
                (a.failure.value for a in attempts if a.failure is not None),
                "NO_ANSWER" if value is None else "COUNT",
            )
            log.info("lines.fallback", failure=failure, ms=ms, kinds=_kinds(request.lines))
            return configured(request, ms=ms, failure=failure)
        texts: list[str] = []
        records: list[LineRecord] = []
        for line, text in zip(request.lines, value.lines, strict=True):
            problems = line_problems(text, line, request.internal, self._validator)
            if problems:
                texts.append(line.fallback)
                records.append(line_record(line, "configured", ms=ms, problems=problems))
            else:
                texts.append(" ".join(text.split()))
                records.append(line_record(line, "model", ms=ms))
        log.info(
            "lines.done",
            ms=ms,
            kinds=_kinds(request.lines),
            sources=[r.source for r in records],
            problems=sorted({p for r in records for p in r.problems}),
        )
        return Worded(texts=tuple(texts), records=tuple(records))


def render_input(message: str, lines: tuple[LineAsk, ...]) -> str:
    items = []
    for line in lines:
        item: dict[str, object] = {"kind": line.kind.value}
        if line.goal is not None:
            item["goal"] = line.goal.about
        if line.understood:
            item["understood"] = list(line.understood)
        if line.switched:
            item["switched"] = True
        if line.again:
            item["again"] = True
        if line.reason:
            item["reason"] = line.reason
        if line.also:
            item["also"] = [goal.about for goal in line.also]
        if line.more:
            item["more"] = True
        items.append(item)
    return json.dumps({"message": message, "lines": items}, ensure_ascii=False)


def max_chars(line: LineAsk) -> int:
    return MAX_COVERING_CHARS if line.also or line.more else MAX_LINE_CHARS


def line_problems(
    text: str, line: LineAsk, internal: frozenset[str], validator: ResponseValidator
) -> list[str]:
    """The checks a model line must pass, by kind (never the text): length, one line, a
    question only where the kind asks one, no internal name (but its own requests' workflow
    titles and menu labels), and the response validator (every number, date or
    identifier grounded in what the line was given; no claim that something was done)."""
    problems: list[str] = []
    stripped = text.strip()
    if not stripped:
        return ["empty"]
    if len(stripped) > max_chars(line):
        problems.append("too_long")
    if "\n" in stripped:
        problems.append("lines")
    if line.kind in QUESTIONS and not stripped.endswith("?"):
        problems.append("not_a_question")
    if line.kind not in QUESTIONS and "?" in stripped:
        problems.append("question")
    if names_in(stripped, refused_names(internal, line)):
        problems.append("internal_name")
    evidence = [*line.understood, *(goal.about for goal in line.goals)]
    if line.reason:
        evidence.append(line.reason)
    report = validator.validate(stripped, EvidenceBundle(extra_values=tuple(evidence)))
    summary = report.summary()
    problems.extend(f"ungrounded:{kind}" for kind in summary["ungrounded"])
    problems.extend(f"claim:{claim}" for claim in summary["unconfirmed_claims"])
    return problems


def _kinds(lines: tuple[LineAsk, ...]) -> list[str]:
    return [line.kind.value for line in lines]
