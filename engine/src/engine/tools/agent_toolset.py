"""`GatewayToolset`: a node's declared `READ` operations as the tools of one agent run.

The bridge between two ports: the agent runner calls an `AgentToolset`; every call goes on to
the visit's scoped gateway, so it is validated, bounded by the deadline and recorded as a
`tool_call` like any other read, and its `tool_call_id` is the evidence ref the model may cite.

What reaches the model is kept to what it needs: fields a connector marks as personal data are
withheld from results, and a failure is a stable code with a fixed sentence, never the
provider's message.

Arguments the workflow binds are not the model's to choose: they are left out of the schema it
sees, refused when it sends them anyway, and added here on the way to the gateway.
"""

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, JsonValue, RootModel, create_model
from pydantic.errors import PydanticInvalidForJsonSchema
from pydantic_core import to_jsonable_python

from engine.models.agent_run import SUBMIT_TOOL_NAME, inline_schema_refs
from engine.models.toolset import (
    AgentToolFailure,
    AgentToolResult,
    AgentToolSpec,
    AgentToolSuccess,
)
from engine.nodes.ports import ScopedToolGateway
from engine.tools.errors import ToolErrorCategory
from engine.tools.redaction import PiiRedactor
from engine.tools.results import Failure, ToolResult
from engine.tools.sdk import OperationSpec

MAX_FUNCTION_NAME_CHARS = 64
_NOT_IN_A_FUNCTION_NAME = re.compile(r"[^a-zA-Z0-9_]")
_REASON_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")

_FAILURE_MESSAGES: Mapping[ToolErrorCategory, str] = {
    ToolErrorCategory.INVALID_INPUT: "The arguments were not accepted.",
    ToolErrorCategory.AUTH: "The system refused access.",
    ToolErrorCategory.NOT_FOUND: "Nothing was found for these arguments.",
    ToolErrorCategory.CONFLICT: "The record's current state does not allow this.",
    ToolErrorCategory.RATE_LIMITED: "The system is busy and did not answer.",
    ToolErrorCategory.TRANSIENT: "The system did not answer.",
    ToolErrorCategory.BUSINESS_REJECTION: "The system declined the request.",
    ToolErrorCategory.SCHEMA_MISMATCH: "The system's answer could not be read.",
    ToolErrorCategory.UNKNOWN_OUTCOME: "The outcome of the call is not known.",
    ToolErrorCategory.NOT_READY: "The tool is not available here.",
}


@runtime_checkable
class DescribedToolGateway(ScopedToolGateway, Protocol):
    """A scoped gateway that can also say what its operations do and take."""

    async def call(
        self,
        name: str,
        request: Mapping[str, object] | BaseModel,
        *,
        deadline: datetime | None = None,
    ) -> ToolResult: ...

    def describe(self, name: str) -> OperationSpec | None:
        """The contract of a tool this node may call; None when there is no such operation."""
        ...


@dataclass(frozen=True, slots=True)
class ToolsetProblem:
    """Why the declared tools cannot be given to an agent."""

    message: str


class ToolData(RootModel[JsonValue]):
    """An operation's result as the JSON the model reads."""


@dataclass(frozen=True, slots=True)
class _AgentTool:
    operation: str
    spec: AgentToolSpec
    redactor: PiiRedactor
    reasons: Mapping[str, str]
    """The operation's own sentence per business error code it declares."""
    bound: Mapping[str, object]
    """The arguments the workflow fixed for this run."""


class GatewayToolset:
    """Implements `AgentToolset`. Build with `gateway_toolset`; one per run."""

    def __init__(
        self,
        gateway: DescribedToolGateway,
        tools: Sequence[_AgentTool],
        *,
        deadline: datetime | None,
    ) -> None:
        self._gateway = gateway
        self._tools = {tool.spec.name: tool for tool in tools}
        self._deadline = deadline
        self._evidence: set[str] = set()

    @property
    def evidence_refs(self) -> frozenset[str]:
        """The `tool_call_id` of every call that returned a result so far in this run. A failed
        call is recorded too, but it shows nothing, so nothing can rest on it."""
        return frozenset(self._evidence)

    def operation_name(self, function_name: str) -> str | None:
        """The operation behind a function name the model used; None if it is not one of ours."""
        tool = self._tools.get(function_name)
        return None if tool is None else tool.operation

    def specs(self) -> Sequence[AgentToolSpec]:
        return tuple(tool.spec for tool in self._tools.values())

    async def call(self, name: str, args: BaseModel) -> AgentToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return AgentToolFailure(code="UNKNOWN_TOOL", message="There is no such tool.")
        request: Mapping[str, object] | BaseModel = args
        if tool.bound:
            given = args.model_dump(by_alias=True, exclude_unset=True)
            request = {**given, **tool.bound}
        result = await self._gateway.call(tool.operation, request, deadline=self._deadline)
        ref = None if result.tool_call_id is None else str(result.tool_call_id)
        if isinstance(result, Failure):
            return _failure(result, tool.reasons, ref)
        if ref is not None:
            self._evidence.add(ref)
        data: JsonValue = to_jsonable_python(result.data)
        return AgentToolSuccess(
            data=ToolData(tool.redactor.redact(data)), evidence_ref=ref, citable=True
        )


def gateway_toolset(
    gateway: DescribedToolGateway,
    names: Iterable[str],
    *,
    deadline: datetime | None,
    bound: Mapping[str, Mapping[str, object]] | None = None,
) -> GatewayToolset | ToolsetProblem:
    """The toolset over the operations `names`; `bound` holds, per operation, the arguments the
    workflow fixed. A write (V008) and an identity input left to the model (V044) are refused
    here as well as by validation: a draft may run before it is validated."""
    tools: list[_AgentTool] = []
    taken = {SUBMIT_TOOL_NAME}
    for name in dict.fromkeys(names):
        operation = gateway.describe(name)
        if operation is None:
            return ToolsetProblem(f"tool '{name}' is not available")
        if operation.op_class.is_write:
            return ToolsetProblem(f"tool '{name}' is {operation.op_class.value}, not READ")
        fixed = dict((bound or {}).get(name, {}))
        problem = _binding_problem(operation, fixed)
        if problem is not None:
            return ToolsetProblem(problem)
        request_model = _open_arguments(operation.request, fixed)
        try:
            inline_schema_refs(request_model.model_json_schema())
        except (ValueError, PydanticInvalidForJsonSchema):
            return ToolsetProblem(f"the input of tool '{name}' has no flat JSON schema")
        function_name = _function_name(name, taken)
        taken.add(function_name)
        tools.append(
            _AgentTool(
                operation=name,
                spec=AgentToolSpec(
                    name=function_name,
                    description=_description(operation),
                    request_model=request_model,
                ),
                redactor=PiiRedactor.for_type(operation.response),
                reasons=operation.business_error_labels,
                bound=fixed,
            )
        )
    return GatewayToolset(gateway, tools, deadline=deadline)


def _binding_problem(operation: OperationSpec, bound: Mapping[str, object]) -> str | None:
    inputs = {info.alias or name for name, info in operation.request.model_fields.items()}
    unknown = sorted(set(bound) - inputs)
    if unknown:
        return f"tool '{operation.name}' has no input {', '.join(unknown)} to bind"
    open_identity = [name for name in operation.identity_inputs if name not in bound]
    if open_identity:
        return f"tool '{operation.name}' needs {', '.join(open_identity)} bound by the workflow"
    return None


def _open_arguments(request: type[BaseModel], bound: Mapping[str, object]) -> type[BaseModel]:
    """The arguments left to the model. Anything else it sends is refused, so a bound argument
    is never silently merged; the gateway still validates the whole request."""
    if not bound:
        return request
    fields: dict[str, Any] = {
        name: (info.annotation, info)
        for name, info in request.model_fields.items()
        if (info.alias or name) not in bound
    }
    config = request.model_config.copy()
    config["extra"] = "forbid"
    return create_model(request.__name__, __config__=config, __doc__=request.__doc__, **fields)


def _function_name(operation: str, taken: set[str]) -> str:
    """`orders.get_item` → `orders_get_item`, unique in the run (`_2`, `_3`, ... on a clash)."""
    base = _NOT_IN_A_FUNCTION_NAME.sub("_", operation)
    if not base or base[0].isdigit():
        base = f"_{base}"
    candidate = base[:MAX_FUNCTION_NAME_CHARS]
    number = 1
    while candidate in taken:
        number += 1
        suffix = f"_{number}"
        candidate = base[: MAX_FUNCTION_NAME_CHARS - len(suffix)] + suffix
    return candidate


def _description(operation: OperationSpec) -> str:
    parts = [part.strip() for part in (operation.title, operation.description) if part]
    return "\n".join(parts) or operation.name


def _failure(result: Failure, reasons: Mapping[str, str], ref: str | None) -> AgentToolFailure:
    reason = result.business_reason
    code = result.category.value
    message = _FAILURE_MESSAGES[result.category]
    if reason is not None and _REASON_CODE.fullmatch(reason):
        code, message = reason, reasons.get(reason, message)
    return AgentToolFailure(code=code, message=message, evidence_ref=ref)


def render_input(values: Mapping[str, object], unknown: Sequence[str]) -> str:
    """The run's input as JSON text: named values, and the names that have no value."""
    data: dict[str, object] = {"input": to_jsonable_python(dict(values))}
    if unknown:
        data["unknown"] = list(unknown)
    return json.dumps(data, ensure_ascii=False)
