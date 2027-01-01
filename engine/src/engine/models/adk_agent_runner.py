"""`AdkAgentRunner`: `AgentRunner` on Google ADK. Only `google.adk` importer.

One ephemeral `LlmAgent` + `InMemoryRunner` per call; the in-memory session is discarded when
the call returns (no ADK persistence, memory, workflow, or agent transfer). ADK's
`google.genai` vocabulary comes from `engine.models.genai_client`.

Guards are ours (`engine.models.agent_run`): the before-tool callback enforces the allow-list
and tool-call budget; the before-model callback enforces the token budget;
`RunConfig.max_llm_calls` caps model round trips; `asyncio.timeout` caps wall clock. The typed
result arrives through a `submit_result` tool whose parameters are the output schema; without it,
a `ModelClient.structured()` call over the transcript is the fallback.
It relies on ADK 2.x behaviour.
"""

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from google.adk.agents import LlmAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.events.event import Event
from google.adk.models.google_llm import Gemini
from google.adk.models.llm_request import LlmRequest
from google.adk.runners import InMemoryRunner
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from pydantic import BaseModel, SecretStr

from engine.domain.clock import Clock
from engine.models.agent_run import (
    SUBMIT_TOOL_DESCRIPTION,
    SUBMIT_TOOL_NAME,
    AgentRunState,
    NeedsFallback,
    inline_schema_refs,
)
from engine.models.audit import ModelCallRecorder
from engine.models.audit_records import agent_run_record
from engine.models.genai_client import (
    API_ERRORS,
    GEMINI_MAX_CONTEXT_TOKENS,
    FunctionDeclaration,
    GeminiClient,
    api_error_failure,
    build_generate_config,
    close_gemini_client,
    enum_name,
    function_declaration,
    new_gemini_client,
    usage_from_metadata,
    user_text_content,
)
from engine.models.port import (
    AgentFailure,
    AgentRequest,
    AgentResult,
    AgentSuccess,
    Capabilities,
    ModelClient,
    ModelFailure,
    ModelFailureKind,
    ModelNotConfigured,
    StructuredRequest,
    TextPart,
)
from engine.models.prompts import (
    AGENT_OUTPUT_DISCIPLINE,
    ENGINE_SYSTEM_PROMPT,
    SUBMIT_ONLY_DISCIPLINE,
    TRANSCRIPT_INSTRUCTION,
)
from engine.models.structured_output import SAFETY_FINISH_REASONS
from engine.models.tiers import TierConfig, TierTable, require_tier
from engine.models.toolset import AgentToolset, AgentToolSpec
from engine.observability.logging import get_logger

log = get_logger(__name__)

APP_NAME = "engine"
AGENT_NAME = "engine_agent"
USER_ID = "engine"


class _TokenBudgetExhausted(Exception):
    """Internal: stops the ADK loop before another model call; becomes `BUDGET_EXCEEDED`."""


class AdkAgentRunner:
    """Bounded agent runs over an `AgentToolset`; the same adapter serves `AGENT` and binding."""

    capabilities: ClassVar[Capabilities] = Capabilities(
        structured_output=True,
        image_input=False,
        tool_calling=True,
        parallel_tools=True,
        context_caching=True,
        max_context_tokens=GEMINI_MAX_CONTEXT_TOKENS,
    )

    def __init__(
        self,
        *,
        api_key: SecretStr | None,
        tiers: TierTable,
        fallback: ModelClient,
        recorder: ModelCallRecorder,
        clock: Clock,
    ) -> None:
        self._api_key = api_key
        self._tiers = tiers
        self._fallback = fallback
        self._recorder = recorder
        self._clock = clock
        self._client: GeminiClient | None = None
        self._models: dict[str, Gemini] = {}

    async def aclose(self) -> None:
        """Close the shared HTTP connection pool (if a run ever opened one)."""
        if self._client is not None:
            await close_gemini_client(self._client)
            self._client = None
            self._models.clear()

    def _model(self, tier: TierConfig, api_key: SecretStr) -> Gemini:
        """One ADK model object per model id over one shared client: no TLS handshake per run
        inside the binding agent's few-second budget."""
        if self._client is None:
            self._client = new_gemini_client(api_key)
        model = self._models.get(tier.model_id)
        if model is None:
            model = Gemini(model=tier.model_id, client=self._client)
            self._models[tier.model_id] = model
        return model

    async def run[T: BaseModel](self, req: AgentRequest[T], tools: AgentToolset) -> AgentResult[T]:
        tier = req.model if req.model is not None else require_tier(self._tiers, req.tier)
        if self._api_key is None:
            raise ModelNotConfigured("GOOGLE_API_KEY is not set; the Gemini adapters need it.")
        specs = list(tools.specs())
        state = AgentRunState(
            specs=specs, output_schema=req.output_schema, budget=req.budget, check=req.check
        )
        started = self._clock.now()
        result = await self._run_bounded(req, tier, tools, specs, state, self._api_key)
        latency_ms = int((self._clock.now() - started).total_seconds() * 1000)
        await self._recorder.record(
            agent_run_record(
                req=req,
                tier=tier,
                tool_names=[spec.name for spec in specs],
                result=result,
                model_calls=state.model_calls,
                latency_ms=latency_ms,
            )
        )
        log.info(
            "model.agent_run",
            tier=tier.tier.value,
            model_id=tier.model_id,
            outcome="ok" if isinstance(result, AgentSuccess) else result.kind.value,
            tool_calls=len(result.tool_calls),
            model_calls=state.model_calls,
            latency_ms=latency_ms,
        )
        return result

    async def _run_bounded[T: BaseModel](
        self,
        req: AgentRequest[T],
        tier: TierConfig,
        tools: AgentToolset,
        specs: Sequence[AgentToolSpec],
        state: AgentRunState[T],
        api_key: SecretStr,
    ) -> AgentResult[T]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + req.budget.timeout_s
        try:
            async with asyncio.timeout_at(deadline):
                await self._drive_adk(req, tier, tools, specs, state, api_key)
        except TimeoutError:
            return state.failure(
                ModelFailureKind.TIMEOUT,
                f"no result within {req.budget.timeout_s}s",
                tier.model_id,
            )
        except LlmCallsLimitExceededError:
            return state.failure(
                ModelFailureKind.BUDGET_EXCEEDED,
                f"more than {req.budget.max_model_calls} model calls",
                tier.model_id,
            )
        except _TokenBudgetExhausted:
            return state.token_budget_failure(tier.model_id)
        except API_ERRORS as error:
            failure = api_error_failure(error, model_id=tier.model_id)
            return state.failure(failure.kind, failure.detail, tier.model_id)
        ended = state.outcome(model_id=tier.model_id)
        if not isinstance(ended, NeedsFallback):
            return ended
        # The fallback is one more model call of this run, so it needs budget like the others.
        if state.model_calls >= req.budget.max_model_calls:
            return state.failure(
                ModelFailureKind.BUDGET_EXCEEDED,
                f"no result within {req.budget.max_model_calls} model calls",
                tier.model_id,
            )
        remaining_s = deadline - loop.time()
        if remaining_s <= 0:
            return state.failure(
                ModelFailureKind.TIMEOUT, "no time left for the transcript fallback", tier.model_id
            )
        # Outside the run's timeout scope, capped by the remaining budget, so the fallback's
        # own audit record is always written.
        return await self._fallback_from_transcript(req, state, ended, timeout_s=remaining_s)

    async def _drive_adk[T: BaseModel](
        self,
        req: AgentRequest[T],
        tier: TierConfig,
        tools: AgentToolset,
        specs: Sequence[AgentToolSpec],
        state: AgentRunState[T],
        api_key: SecretStr,
    ) -> None:
        def before_tool(
            tool: BaseTool, args: dict[str, Any], tool_context: ToolContext
        ) -> dict[str, Any] | None:
            return state.admit(tool.name)

        def before_model(callback_context: CallbackContext, llm_request: LlmRequest) -> None:
            if state.tokens_exhausted:
                raise _TokenBudgetExhausted

        agent = LlmAgent(
            name=AGENT_NAME,
            model=self._model(tier, api_key),
            # Stable prefix, sent literally (no ADK `{state}` templating) for implicit caching.
            static_instruction="\n\n".join(
                (ENGINE_SYSTEM_PROMPT, req.instructions, output_discipline(specs))
            ),
            tools=[
                *(ToolsetTool(spec, tools, state) for spec in specs),
                SubmitResultTool(req.output_schema, state, declared=req.declared_schema),
            ],
            before_tool_callback=before_tool,
            before_model_callback=before_model,
            generate_content_config=build_generate_config(
                tier,
                # A run with no tools answers only through `submit_result`, so
                # Gemini follows its declared schema (mode ANY); a run with tools stays AUTO.
                only_function=SUBMIT_TOOL_NAME if req.forced_submit and not specs else None,
            ),
            disallow_transfer_to_parent=True,
            disallow_transfer_to_peers=True,
        )
        runner = InMemoryRunner(agent=agent, app_name=APP_NAME)
        try:
            session = await runner.session_service.create_session(
                app_name=APP_NAME, user_id=USER_ID
            )
            async for event in runner.run_async(
                user_id=USER_ID,
                session_id=session.id,
                new_message=user_text_content(req.input),
                run_config=RunConfig(max_llm_calls=req.budget.max_model_calls),
            ):
                observe_event(state, event)
        finally:
            await runner.close()

    async def _fallback_from_transcript[T: BaseModel](
        self,
        req: AgentRequest[T],
        state: AgentRunState[T],
        ended: NeedsFallback,
        *,
        timeout_s: float,
    ) -> AgentResult[T]:
        log.info("model.agent_fallback", tool_calls=len(state.tool_calls))
        structured = await self._fallback.structured(
            StructuredRequest(
                tier=req.tier,
                output_schema=req.output_schema,
                system_prompt=ENGINE_SYSTEM_PROMPT,
                instructions=f"{req.instructions}\n\n{TRANSCRIPT_INSTRUCTION}",
                context=[TextPart(req.input), TextPart(ended.transcript or "(no tool calls)")],
                scope=req.scope,
                timeout_s=timeout_s,
                response_schema=req.declared_schema,
                repair=False,  # exactly one call is left in the budget for it
            )
        )
        if isinstance(structured, ModelFailure):
            return AgentFailure(
                kind=structured.kind,
                detail=f"fallback: {structured.detail}",
                tool_calls=state.tool_calls,
                usage=state.usage + structured.usage,
                model_id=structured.model_id,
                model_calls=state.model_calls + 1,
            )
        return AgentSuccess(
            value=structured.value,
            tool_calls=state.tool_calls,
            usage=state.usage + structured.usage,
            model_id=structured.model_id,
            model_calls=state.model_calls + 1,
            used_fallback=True,
        )


def output_discipline(specs: Sequence[AgentToolSpec]) -> str:
    """How the run must end: gather with the tools first, or (no tools) submit directly."""
    return AGENT_OUTPUT_DISCIPLINE if specs else SUBMIT_ONLY_DISCIPLINE


def observe_event[T: BaseModel](state: AgentRunState[T], event: Event) -> None:
    """Feed one ADK event into the run state; only model turns carry usage/finish reasons."""
    if event.author == "user" or event.get_function_responses():
        return
    finish = enum_name(event.finish_reason) or event.error_code
    # ADK also emits error events (e.g. the llm-call limit) that are not model turns.
    if event.usage_metadata is None and finish not in SAFETY_FINISH_REASONS | {"MAX_TOKENS"}:
        return
    text: str | None = None
    if event.content is not None and event.content.parts:
        texts = [part.text for part in event.content.parts if part.text and not part.thought]
        text = "".join(texts) or None
    state.observe_model_turn(
        usage=usage_from_metadata(event.usage_metadata), finish_reason=finish, text=text
    )


class ToolsetTool(BaseTool):
    """One `AgentToolSpec` as an ADK tool; the body calls our toolset through the run state."""

    def __init__(
        self, spec: AgentToolSpec, toolset: AgentToolset, state: AgentRunState[Any]
    ) -> None:
        super().__init__(name=spec.name, description=spec.description)
        self._spec = spec
        self._toolset = toolset
        self._state = state

    def _get_declaration(self) -> FunctionDeclaration:
        return function_declaration(
            name=self._spec.name,
            description=self._spec.description,
            parameters_json_schema=inline_schema_refs(self._spec.request_model.model_json_schema()),
        )

    async def run_async(self, *, args: dict[str, Any], tool_context: ToolContext) -> Any:
        return await self._state.run_tool(self._spec, self._toolset, args)


class SubmitResultTool(BaseTool):
    """`submit_result`: its parameters are the output schema; acceptance ends the run."""

    def __init__(
        self,
        output_schema: type[BaseModel],
        state: AgentRunState[Any],
        *,
        declared: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(name=SUBMIT_TOOL_NAME, description=SUBMIT_TOOL_DESCRIPTION)
        self._output_schema = output_schema
        self._state = state
        self._declared = declared

    def _get_declaration(self) -> FunctionDeclaration:
        schema = self._declared
        if schema is None:
            schema = self._output_schema.model_json_schema()
        return function_declaration(
            name=SUBMIT_TOOL_NAME,
            description=SUBMIT_TOOL_DESCRIPTION,
            parameters_json_schema=inline_schema_refs(schema),
        )

    async def run_async(self, *, args: dict[str, Any], tool_context: ToolContext) -> Any:
        payload, accepted = self._state.submit(args)
        if accepted:
            # In ADK, a function response with skip_summarization is a final response,
            # so the loop stops without another model round trip.
            tool_context.actions.skip_summarization = True
        return payload
