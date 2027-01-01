"""Vendor-free state and rules of one agent run.

`AdkAgentRunner` is a thin shell around ADK; the guards and translations live here so they
are unit-tested without a model (OPEN-DECISIONS):

- `admit` is the before-tool guard: allow-list (`specs` + `submit_result`) and tool-call budget;
- `run_tool` validates the model's arguments, calls the toolset, records the call, and returns
  the payload the model sees; `submit` validates the final typed output;
- `observe_model_turn` sums usage and notes safety/truncation finishes;
- `outcome` decides success, typed failure, or the transcript fallback.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, JsonValue, ValidationError

from engine.models.port import (
    AgentBudget,
    AgentFailure,
    AgentSuccess,
    AgentToolCallRecord,
    ModelFailureKind,
    Usage,
)
from engine.models.structured_output import (
    SAFETY_FINISH_REASONS,
    TRUNCATION_FINISH_REASONS,
    format_validation_errors,
)
from engine.models.toolset import (
    AgentToolFailure,
    AgentToolResult,
    AgentToolset,
    AgentToolSpec,
    AgentToolSuccess,
)
from engine.observability.logging import get_logger

log = get_logger(__name__)

SUBMIT_TOOL_NAME = "submit_result"
SUBMIT_TOOL_DESCRIPTION = "Submit the final answer. Call exactly once, as your last action."

# Bounds on model-controlled text we log or replay into the fallback prompt.
MAX_TOOL_NAME_CHARS = 64
MAX_TRANSCRIPT_ENTRY_CHARS = 2000

type ToolPayload = dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class NeedsFallback:
    """The run ended without `submit_result`; derive the value from the transcript."""

    transcript: str


class AgentRunState[T: BaseModel]:
    """Mutable bookkeeping for exactly one run. Not shared across runs or tasks."""

    def __init__(
        self,
        *,
        specs: Sequence[AgentToolSpec],
        output_schema: type[T],
        budget: AgentBudget,
        check: Callable[[T], str | None] | None = None,
    ) -> None:
        self._specs = {spec.name: spec for spec in specs}
        if SUBMIT_TOOL_NAME in self._specs:
            raise ValueError(f"tool name {SUBMIT_TOOL_NAME!r} is reserved by the agent runner")
        self._output_schema = output_schema
        self._check = check
        self.corrections = 0
        """Results the run's `check` sent back for correction (at most one)."""
        self._budget = budget
        self._admitted = 0
        self._records: list[AgentToolCallRecord] = []
        self._transcript: list[str] = []
        self.submitted: T | None = None
        self.usage = Usage()
        self.model_calls = 0
        self.safety_finish: str | None = None
        self.truncated = False

    @property
    def tokens_exhausted(self) -> bool:
        """The run used up its token budget: no further tool or model call may start."""
        limit = self._budget.max_tokens
        return limit is not None and self.usage.total_tokens >= limit

    @property
    def tool_calls(self) -> tuple[AgentToolCallRecord, ...]:
        return tuple(self._records)

    def admit(self, name: str) -> ToolPayload | None:
        """Before-tool guard. `None` lets the call run; a payload replaces the call's result."""
        if name == SUBMIT_TOOL_NAME:
            if self.submitted is not None:
                return _error("ALREADY_SUBMITTED", "The result was already submitted.")
            return None
        if name not in self._specs:
            # The name is model-chosen: truncate before it reaches logs, records, or the model.
            shown = name[:MAX_TOOL_NAME_CHARS]
            log.warning("agent.tool_rejected", tool=shown, reason="not_allowed")
            return self._refuse(shown, "TOOL_NOT_ALLOWED", f"{shown} is not an available tool.")
        if self.tokens_exhausted:
            return self._refuse(
                name, "TOKEN_BUDGET_EXHAUSTED", "The run's token budget is used up."
            )
        if self._admitted >= self._budget.max_tool_calls:
            return self._refuse(
                name,
                "TOOL_BUDGET_EXHAUSTED",
                f"No tool calls left. Call {SUBMIT_TOOL_NAME} now with your best answer.",
            )
        self._admitted += 1
        return None

    def _refuse(self, name: str, code: str, message: str) -> ToolPayload:
        """Refused calls are recorded too, so the audit shows every attempt."""
        self._records.append(
            AgentToolCallRecord(seq=len(self._records) + 1, name=name, ok=False, error_code=code)
        )
        return _error(code, message)

    async def run_tool(
        self, spec: AgentToolSpec, toolset: AgentToolset, raw_args: Mapping[str, object]
    ) -> ToolPayload:
        """Validate arguments, call the toolset, record the call; returns what the model sees."""
        try:
            args = spec.request_model.model_validate(dict(raw_args))
        except ValidationError as error:
            result: AgentToolResult = AgentToolFailure(
                code="INVALID_ARGUMENTS", message=format_validation_errors(error)
            )
        else:
            try:
                result = await toolset.call(spec.name, args)
            except Exception:
                # A raising toolset is a bug; the run still ends typed (tool exceptions
                # become tool failures) and the traceback is logged.
                log.exception("agent.tool_raised", tool=spec.name)
                result = AgentToolFailure(code="INTERNAL", message="The tool failed.")
        payload = tool_payload(result)
        self._records.append(
            AgentToolCallRecord(
                seq=len(self._records) + 1,
                name=spec.name,
                ok=isinstance(result, AgentToolSuccess),
                evidence_ref=result.evidence_ref,
                error_code=result.code if isinstance(result, AgentToolFailure) else None,
            )
        )
        self._transcript.append(
            _clip(f"tool {spec.name}({_json(dict(raw_args))}) -> {_json(payload)}")
        )
        return payload

    def submit(self, raw_args: Mapping[str, object]) -> tuple[ToolPayload, bool]:
        """Validate the final output. Returns (payload, accepted); a rejection lets it retry.

        The first accepted value wins (two `submit_result` calls in one parallel turn both pass
        the guard).
        """
        if self.submitted is not None:
            return _error("ALREADY_SUBMITTED", "The result was already submitted."), False
        try:
            value = self._output_schema.model_validate(dict(raw_args))
        except ValidationError as error:
            return _error("INVALID_RESULT", format_validation_errors(error)), False
        problem = self._check(value) if self._check is not None else None
        calls_left = self._budget.max_model_calls - self.model_calls
        can_correct = calls_left > 0 and not self.tokens_exhausted
        if problem is not None and self.corrections == 0 and can_correct:
            # One corrected result; a second miss is accepted as it is, and so is
            # the first when no model call is left for a correction (the caller treats what
            # the check flags as absent; going past the budget would lose the whole result).
            self.corrections += 1
            log.info("agent.result_checked", problem=problem[:MAX_TRANSCRIPT_ENTRY_CHARS])
            return _error("INVALID_RESULT", problem), False
        self.submitted = value
        return {"ok": True}, True

    def observe_model_turn(
        self, *, usage: Usage, finish_reason: str | None, text: str | None
    ) -> None:
        self.model_calls += 1
        self.usage = self.usage + usage
        if finish_reason in SAFETY_FINISH_REASONS:
            self.safety_finish = finish_reason
        if finish_reason in TRUNCATION_FINISH_REASONS:
            self.truncated = True
        if text:
            self._transcript.append(_clip(f"agent: {text}"))

    def outcome(self, *, model_id: str) -> AgentSuccess[T] | AgentFailure | NeedsFallback:
        """Decide how the loop ended (after it stopped on its own, not on a budget error)."""
        if self.submitted is not None:
            return AgentSuccess(
                value=self.submitted,
                tool_calls=self.tool_calls,
                usage=self.usage,
                model_id=model_id,
                model_calls=self.model_calls,
            )
        if self.safety_finish is not None:
            return self.failure(
                ModelFailureKind.SAFETY_BLOCKED, f"finish reason {self.safety_finish}", model_id
            )
        if self.truncated:
            return self.failure(ModelFailureKind.TRUNCATED, "output hit max tokens", model_id)
        if self.tokens_exhausted:
            return self.token_budget_failure(model_id)
        return NeedsFallback(transcript="\n".join(self._transcript))

    def token_budget_failure(self, model_id: str) -> AgentFailure:
        return self.failure(
            ModelFailureKind.BUDGET_EXCEEDED,
            f"used {self.usage.total_tokens} of {self._budget.max_tokens} tokens",
            model_id,
        )

    def failure(self, kind: ModelFailureKind, detail: str, model_id: str) -> AgentFailure:
        return AgentFailure(
            kind=kind,
            detail=detail,
            tool_calls=self.tool_calls,
            usage=self.usage,
            model_id=model_id,
            model_calls=self.model_calls,
        )


def tool_payload(result: AgentToolResult) -> ToolPayload:
    """What the model sees of a call; a citable one starts with the `evidence_ref` to cite (first,
    so a clipped transcript keeps it)."""
    if isinstance(result, AgentToolFailure):
        return _error(result.code, result.message)
    payload: ToolPayload = {"ok": True, "result": result.data.model_dump(mode="json")}
    if result.citable and result.evidence_ref is not None:
        return {"evidence_ref": result.evidence_ref, **payload}
    return payload


def inline_schema_refs(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Replace `$ref`s into `$defs` with the definitions (function declarations stay flat).

    Recursive models cannot be inlined and raise `ValueError`: agent tool arguments and
    outputs must be simple.
    """
    definitions: Mapping[str, Any] = schema.get("$defs", {})

    def resolve(node: object, trail: tuple[str, ...]) -> object:
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/$defs/"):
                name = ref.removeprefix("#/$defs/")
                if name in trail:
                    raise ValueError(f"recursive schema {name!r} cannot be used by an agent")
                merged = {**definitions[name], **{k: v for k, v in node.items() if k != "$ref"}}
                return resolve(merged, (*trail, name))
            return {k: resolve(v, trail) for k, v in node.items() if k != "$defs"}
        if isinstance(node, list):
            return [resolve(item, trail) for item in node]
        return node

    resolved = resolve(dict(schema), ())
    if not isinstance(resolved, dict):
        raise TypeError("a JSON schema must be an object")
    return resolved


def _error(code: str, message: str) -> ToolPayload:
    return {"ok": False, "error": {"code": code, "message": message}}


def _clip(entry: str) -> str:
    if len(entry) <= MAX_TRANSCRIPT_ENTRY_CHARS:
        return entry
    return entry[:MAX_TRANSCRIPT_ENTRY_CHARS] + " …[truncated]"


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)
