"""`TurnReader`: one reading per typed message.

One ADK run with no tools answering through `submit_result`, on the `binding`
tier. The run must answer through `submit_result` (`forced_submit`), whose schema
limits intent ids to this call's catalog; a reading naming an id the context does not list
is sent back once for a corrected one (`reading_schema.unknown_ids`). Models are tried in
order (the primary, then configured fallbacks) inside one time budget: the primary is capped
at `primary_attempt_s`, every later model gets what is left, and no attempt starts with less
than `min_attempt_s` left. Any typed failure moves to the next model; when none answered the
result is `Unread` and the rules decide without a reading (the word screen, then the pending
question again with an emergency button). Every attempt is recorded in `model_call` (purpose
`UNDERSTANDING`) by the runner, with its real model id.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel

from engine.conversation.reading import Reading
from engine.conversation.reading_input import ReadingInput
from engine.conversation.reading_prompt import READING_INSTRUCTIONS, READING_PROMPT_VERSION
from engine.conversation.reading_schema import (
    ReadingIds,
    correction,
    declared_schema,
    unknown_ids,
)
from engine.conversation.sentiment import Sentiment
from engine.domain.clock import Clock
from engine.models.port import (
    AgentBudget,
    AgentFailure,
    AgentRequest,
    AgentRunner,
    ModelCallScope,
    ModelFailureKind,
    ModelPurpose,
)
from engine.models.tiers import ModelChain, Tier, TierConfig
from engine.models.toolset import NoAgentTools
from engine.observability.logging import get_logger

log = get_logger(__name__)

VOICE_PROMPT_VERSION = READING_PROMPT_VERSION + "+voice2"
VOICE_INSTRUCTIONS = """
This message is a speech-to-text transcript of a phone call; it may be in any language or
script, and may have been translated.
- Expect misheard, missing or repeated words, fillers ("um", "hello", "yes yes") and no
  punctuation. Read the most likely meaning while keeping every field's evidence rules.
- The caller cannot see or tap options. They may choose by the option's label, part of it,
  its meaning, or its position ("the first one", "second", "last one"). Never choose an
  option the transcript does not support, and never infer consent to a write.
- A number's value and its quote must remain grounded in this transcript, as the ordinary
  answer rules require. Do not invent digits, reorder them or take them from earlier turns.
- A lone "hello" or "are you there" while a question is pending does not answer it:
  leave answer null. Greetings, thanks and chit-chat keep the ordinary reading rules.
"""


@dataclass(frozen=True, slots=True, kw_only=True)
class ReadingBudget:
    timeout_s: float = 8.0
    primary_attempt_s: float = 3.0
    min_attempt_s: float = 0.8
    max_model_calls: int = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class Attempt:
    model_id: str
    position: int
    """0 = the primary model."""
    ms: int
    model_calls: int
    failure: ModelFailureKind | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Read:
    reading: Reading
    attempts: tuple[Attempt, ...]

    @property
    def model_calls(self) -> int:
        return sum(a.model_calls for a in self.attempts)


@dataclass(frozen=True, slots=True, kw_only=True)
class Unread:
    """Every model failed, or no time was left for one."""

    attempts: tuple[Attempt, ...]

    @property
    def model_calls(self) -> int:
        return sum(a.model_calls for a in self.attempts)


@dataclass(frozen=True, slots=True, kw_only=True)
class ReadingRequest:
    tenant_id: str
    conversation_id: UUID
    turn_id: UUID
    text: str
    input: ReadingInput


class Reader(Protocol):
    async def read(self, request: ReadingRequest) -> Read | Unread: ...


class TurnReader:
    """Implements `Reader`; one per process (wired in the conversation assembly)."""

    def __init__(
        self,
        runner: AgentRunner,
        *,
        chain: ModelChain,
        budget: ReadingBudget,
        clock: Clock,
        sentiment: Sentiment | None = None,
    ) -> None:
        if not chain:
            raise ValueError("the reading needs at least one model")
        self._runner = runner
        self._chain = chain
        self._budget = budget
        self._clock = clock
        sentiment = sentiment or Sentiment()
        self._signals = sentiment.names
        self._instructions = READING_INSTRUCTIONS + sentiment.instructions
        self._prompt_suffix = sentiment.prompt_suffix

    async def read(self, request: ReadingRequest) -> Read | Unread:
        """Raises `ModelNotConfigured` (a configuration fault), never for model behaviour."""
        model_input = request.input.render(request.text)
        spoken = request.input.spoken
        scope = ModelCallScope(
            tenant_id=request.tenant_id,
            purpose=ModelPurpose.UNDERSTANDING,
            prompt_ref=(VOICE_PROMPT_VERSION if spoken else READING_PROMPT_VERSION)
            + self._prompt_suffix,
            conversation_id=request.conversation_id,
            turn_id=request.turn_id,
        )

        ids = ReadingIds.of(request.input)
        declared = declared_schema(ids, self._signals)

        def check(reading: Reading) -> str | None:
            return correction(unknown_ids(reading, ids))

        def ask(model: TierConfig, cap: float) -> AgentRequest[Reading]:
            return AgentRequest(
                tier=Tier.BINDING,
                model=model,
                output_schema=Reading,
                declared_schema=declared,
                check=check,
                forced_submit=True,
                instructions=self._instructions + (VOICE_INSTRUCTIONS if spoken else ""),
                input=model_input,
                budget=AgentBudget(
                    max_tool_calls=0, max_model_calls=self._budget.max_model_calls, timeout_s=cap
                ),
                scope=scope,
            )

        value, attempts = await run_chain(
            self._runner,
            self._chain,
            ask,
            budget=self._budget,
            clock=self._clock,
            event="reading",
        )
        if value is None:
            return Unread(attempts=attempts)
        return Read(reading=value, attempts=attempts)


async def run_chain[T: BaseModel](
    runner: AgentRunner,
    chain: ModelChain,
    ask: Callable[[TierConfig, float], AgentRequest[T]],
    *,
    budget: ReadingBudget,
    clock: Clock,
    event: str,
    spent_s: float = 0.0,
) -> tuple[T | None, tuple[Attempt, ...]]:
    """Try the chain's models in order within `budget.timeout_s` less `spent_s`: the primary capped
    at `primary_attempt_s`, each later model gets what is left, and no attempt starts with less than
    `min_attempt_s` left. Returns the first typed value (None when every model failed or no time was
    left) and every attempt."""
    started = clock.now()
    attempts: list[Attempt] = []
    for position, model in enumerate(chain):
        elapsed = (clock.now() - started).total_seconds()
        remaining = budget.timeout_s - spent_s - elapsed
        if remaining < budget.min_attempt_s:
            break
        cap = min(budget.primary_attempt_s, remaining) if position == 0 else remaining
        began = clock.now()
        result = await runner.run(ask(model, cap), NoAgentTools())
        ms = int((clock.now() - began).total_seconds() * 1000)
        if isinstance(result, AgentFailure):
            attempts.append(
                Attempt(
                    model_id=model.model_id,
                    position=position,
                    ms=ms,
                    model_calls=result.model_calls,
                    failure=result.kind,
                )
            )
            log.warning(
                f"{event}.attempt_failed",
                kind=result.kind.value,
                model_id=model.model_id,
                position=position,
            )
            continue
        attempts.append(
            Attempt(
                model_id=result.model_id or model.model_id,
                position=position,
                ms=ms,
                model_calls=result.model_calls,
            )
        )
        return result.value, tuple(attempts)
    log.warning(f"{event}.unread", attempts=len(attempts))
    return None, tuple(attempts)
