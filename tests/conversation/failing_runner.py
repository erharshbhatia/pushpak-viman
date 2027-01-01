"""A stub `AgentRunner` that only fails.

It never produces a reading: each run returns a typed failure, or "never answers in time"
(the clock moves by the run's whole cap, then `TIMEOUT`). Model-down behaviour is tested with
it in ordinary tests; readings themselves always come from real Gemini or a constructed queue.
"""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from pydantic import BaseModel

from engine.domain.clock import FrozenClock
from engine.models.port import (
    AgentFailure,
    AgentRequest,
    AgentResult,
    Capabilities,
    ModelFailureKind,
)
from engine.models.toolset import AgentToolset

NEVER_IN_TIME = "never answers in time"


@dataclass
class FailingAgentRunner:
    """Each run takes the next planned failure (`ModelFailureKind`, or `NEVER_IN_TIME`); the
    last one repeats. `elapsed` moves the clock for a typed failure (a fast 503 by default)."""

    clock: FrozenClock
    planned: deque[ModelFailureKind | str] = field(default_factory=deque)
    elapsed: timedelta = timedelta(milliseconds=50)
    runs: list[AgentRequest[Any]] = field(default_factory=list)

    @classmethod
    def failing(
        cls,
        clock: FrozenClock,
        plan: Iterable[ModelFailureKind | str],
        *,
        elapsed: timedelta = timedelta(milliseconds=50),
    ) -> "FailingAgentRunner":
        return cls(clock=clock, planned=deque(plan), elapsed=elapsed)

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities(
            structured_output=True,
            image_input=False,
            tool_calling=True,
            parallel_tools=False,
            context_caching=False,
            max_context_tokens=1,
        )

    async def run[T: BaseModel](self, req: AgentRequest[T], tools: AgentToolset) -> AgentResult[T]:
        self.runs.append(req)
        planned = self.planned.popleft() if len(self.planned) > 1 else self.planned[0]
        model_id = req.model.model_id if req.model is not None else req.tier.value
        if planned == NEVER_IN_TIME:
            self.clock.advance(timedelta(seconds=req.budget.timeout_s))
            return AgentFailure(
                kind=ModelFailureKind.TIMEOUT, detail="stub", model_id=model_id, model_calls=1
            )
        self.clock.advance(self.elapsed)
        assert isinstance(planned, ModelFailureKind)
        return AgentFailure(kind=planned, detail="stub", model_id=model_id, model_calls=1)
