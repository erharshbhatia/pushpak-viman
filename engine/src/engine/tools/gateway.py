"""The tool gateway: every connector call runs through one pipeline.

    validate request → readiness → [auth + HTTP inside the connector, with timeout]
    → map errors (incl. 2xx failure bodies) → retry (READ only; TRANSIENT / RATE_LIMITED,
    within the deadline) → validate response → evidence → ToolResult

A READ repeated while one turn is handled is answered from the turn memo.
Not implemented yet: a read cache across turns, circuit breakers, rate
limits, and coalescing. The ACT protocol wraps `call` for writes and uses `reconcile`.
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, TypeAdapter, ValidationError

from engine.domain.clock import Clock
from engine.domain.values import JsonValue
from engine.graph.tools import OpClass, TargetEnvironment
from engine.observability.logging import get_logger
from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.prefetch import PrefetchSnapshots
from engine.tools.results import (
    CallScope,
    Evidence,
    EvidenceSink,
    Failure,
    NoOpEvidenceSink,
    Provenance,
    Success,
    ToolResult,
)
from engine.tools.sdk import (
    BoundOperation,
    Connector,
    Freshness,
    OperationContext,
    OperationOutcome,
    OperationSpec,
    RawResponse,
)
from engine.tools.turn_memo import MemoKey, TurnMemo, request_key
from engine.tools.values import to_value

log = get_logger(__name__)

type Sleep = Callable[[float], Awaitable[None]]
type OperationFault = Callable[[str, CallScope, bool], ToolError | None]

_PREFETCH_MAX_AGES = {Freshness.NEAR: 60.0, Freshness.SLOW: 3600.0, Freshness.STATIC: 86400.0}
_TURN_REUSE = frozenset({Freshness.NEAR, Freshness.SLOW, Freshness.STATIC})


@dataclass(frozen=True, slots=True)
class _Registered:
    operation: BoundOperation
    response: TypeAdapter[object] | None


@dataclass(frozen=True, slots=True)
class _Attempted:
    outcome: OperationOutcome
    attempts: int


class ToolGateway:
    """Runs connector operations by name. Build once at bootstrap with every connector."""

    def __init__(
        self,
        connectors: Iterable[Connector],
        *,
        clock: Clock,
        target: TargetEnvironment,
        evidence: EvidenceSink | None = None,
        sleep: Sleep = asyncio.sleep,
        operation_fault: OperationFault | None = None,
        snapshots: PrefetchSnapshots | None = None,
        turn_memo: TurnMemo | None = None,
    ) -> None:
        self._clock = clock
        self._target = target
        self._evidence = evidence or NoOpEvidenceSink()
        self._sleep = sleep
        self._operation_fault = operation_fault if target is TargetEnvironment.LOCAL else None
        self._snapshots = snapshots
        self._turn_memo = turn_memo
        self._operations: dict[str, _Registered] = {}
        for connector in connectors:
            for bound in connector.operations():
                if bound.spec.name in self._operations:
                    raise ValueError(f"operation {bound.spec.name} is registered twice")
                response = bound.spec.response
                self._operations[bound.spec.name] = _Registered(
                    bound, TypeAdapter(response) if response is not None else None
                )

    def names(self) -> frozenset[str]:
        return frozenset(self._operations)

    def operation(self, name: str) -> BoundOperation | None:
        registered = self._operations.get(name)
        return registered.operation if registered else None

    async def call(
        self, name: str, request: Mapping[str, object] | BaseModel, scope: CallScope
    ) -> ToolResult:
        """Run operation `name`; never raises for business or integration failures."""
        return await self._run(name, request, scope, reconciling=False)

    async def refuse(
        self,
        name: str,
        request: Mapping[str, object] | BaseModel,
        scope: CallScope,
        *,
        message: str,
    ) -> ToolResult:
        """A `NOT_READY` failure without calling (e.g. a tool the node did not declare)."""
        registered = self._operations.get(name)
        package = registered.operation.package if registered else ""
        error = ToolError(ToolErrorCategory.NOT_READY, message=message)
        return await self._failure(name, package, request, error, 0, self._clock.now(), scope)

    async def reconcile(
        self, name: str, request: Mapping[str, object] | BaseModel, scope: CallScope
    ) -> ToolResult:
        """Settle an UNKNOWN outcome of write `name` through its declared reconcile method.

        `Success` = the effect exists (CONFIRMED); `Failure(NOT_FOUND)` = it certainly did not
        happen; any other failure = still unknown. Needs `scope.idempotency_key`."""
        return await self._run(name, request, scope, reconciling=True)

    async def _run(
        self,
        name: str,
        request: Mapping[str, object] | BaseModel,
        scope: CallScope,
        *,
        reconciling: bool,
    ) -> ToolResult:
        started_at = self._clock.now()
        registered = self._operations.get(name)
        if registered is None:
            error = ToolError(ToolErrorCategory.NOT_READY, message=f"unknown operation {name}")
            return await self._failure(name, "", request, error, 0, started_at, scope)
        bound = registered.operation
        spec = bound.spec
        if not spec.graph_visible and scope.traversal_id is not None:
            error = ToolError(ToolErrorCategory.NOT_READY, message="operation is not a graph tool")
            return await self._failure(name, bound.package, {}, error, 0, started_at, scope)
        validated = _validate_request(spec.request, request)
        if isinstance(validated, ToolError):
            return await self._failure(
                name, bound.package, request, validated, 0, started_at, scope
            )
        readiness = spec.readiness.get(self._target)
        if readiness is None or not self._target.accepts(readiness):
            error = ToolError(
                ToolErrorCategory.NOT_READY,
                message=f"{name} is {readiness.value if readiness else 'UNAVAILABLE'} "
                f"in {self._target.value}",
            )
            return await self._failure(name, bound.package, validated, error, 0, started_at, scope)
        handler = bound.reconciler if reconciling else bound.handler
        if handler is None:
            error = ToolError(ToolErrorCategory.NOT_READY, message=f"{name} has no reconcile")
            return await self._failure(name, bound.package, validated, error, 0, started_at, scope)
        if self._snapshots is not None and spec.invalidates_snapshot:
            await self._snapshots.invalidate(scope, bound.package, spec.invalidates_snapshot)
        if self._operation_fault is not None:
            injected = self._operation_fault(name, scope, reconciling)
            if injected is not None:
                _note_undeclared(spec, injected)
                return await self._failure(
                    name, bound.package, validated, injected, 1, started_at, scope
                )
        if spec.op_class.is_write:
            # Nothing read before a write is trusted after it. Emptied before the
            # call, so a read starting while the write is in flight calls; and after it, which
            # also moves the turn's generation on, so a read in flight across the write cannot
            # remember what it saw before (`TurnMemo.put`).
            self._forget_turn(scope)
        remembered = await self._from_turn(registered, validated, started_at, scope)
        if remembered is not None:
            return remembered
        cached = await self._from_snapshot(registered, validated, started_at, scope)
        if cached is not None:
            return cached
        generation = self._turn_generation(spec, scope)
        context = OperationContext(
            idempotency_key=scope.idempotency_key,
            case_id=scope.case_id,
            turn_id=scope.turn_id,
            conversation_id=scope.conversation_id,
            contact=scope.contact,
            caller_address=scope.caller_address,
            turn_session_id=scope.turn_session_id,
        )
        if scope.turn_session_id is not None:
            # Which chat session the call was sent for, so a misplaced save can be traced.
            log.info(
                "tool.turn_session",
                tool=name,
                tool_call_id=None if scope.tool_call_id is None else str(scope.tool_call_id),
                turn_session_id=scope.turn_session_id,
            )
        attempted = await self._attempts(bound, handler, validated, context, scope)
        if spec.op_class.is_write:
            self._forget_turn(scope)
        outcome = attempted.outcome
        if isinstance(outcome, RawResponse):
            return await self._success(
                registered,
                validated,
                outcome,
                attempted.attempts,
                started_at,
                scope,
                reconciling=reconciling,
                remember_in_turn=generation,
            )
        _note_undeclared(spec, outcome)
        return await self._failure(
            name, bound.package, validated, outcome, attempted.attempts, started_at, scope
        )

    def _forget_turn(self, scope: CallScope) -> None:
        if self._turn_memo is not None and scope.turn_id is not None:
            self._turn_memo.forget(scope.turn_id)

    def _turn_generation(self, spec: OperationSpec, scope: CallScope) -> int | None:
        """The generation a called READ is remembered under, or None if it is not."""
        if self._turn_memo is None or scope.turn_id is None or not self._reused_in_turn(spec):
            return None
        return self._turn_memo.start(scope.turn_id, now=self._clock.now())

    def _reused_in_turn(self, spec: OperationSpec) -> bool:
        if self._turn_memo is None or spec.op_class is not OpClass.READ:
            return False
        if spec.turn_reuse is not None:
            return spec.turn_reuse
        return spec.freshness in _TURN_REUSE

    async def _from_turn(
        self, registered: _Registered, request: BaseModel, started_at: datetime, scope: CallScope
    ) -> ToolResult | None:
        """Answer a READ with the result an earlier call of the same turn got."""
        spec = registered.operation.spec
        if self._turn_memo is None or scope.turn_id is None or not self._reused_in_turn(spec):
            return None
        now = self._clock.now()
        held = self._turn_memo.get(scope.turn_id, _memo_key(spec, request, scope), now=now)
        if held is None:
            return None
        # The slot's own bound (`ScopedTools`: a REALTIME slot allows 0) still applies, or a
        # fact filled from the memo would read as stale.
        if (
            scope.prefetch_max_age_s is not None
            and (now - held.observed_at).total_seconds() >= scope.prefetch_max_age_s
        ):
            return None
        log.info("tool.served_from_turn", tool=spec.name, package=registered.operation.package)
        return await self._success(
            registered,
            request,
            RawResponse(data=held.data),
            0,
            started_at,
            scope,
            reconciling=False,
            observed_at=held.observed_at,
            from_turn=True,
        )

    async def _from_snapshot(
        self, registered: _Registered, request: BaseModel, started_at: datetime, scope: CallScope
    ) -> ToolResult | None:
        bound = registered.operation
        hook = bound.spec.snapshot_read
        response = registered.response
        max_age = _PREFETCH_MAX_AGES.get(bound.spec.freshness)
        if (
            not scope.allow_prefetch_data
            or self._snapshots is None
            or hook is None
            or response is None
            or max_age is None
        ):
            return None
        if scope.prefetch_max_age_s is not None:
            max_age = min(max_age, scope.prefetch_max_age_s)
        if max_age <= 0:
            return None
        try:
            snapshot = await self._snapshots.load(scope, now=started_at)
        except Exception as error:
            log.warning(
                "tool.prefetch_unavailable", tool=bound.spec.name, error=type(error).__name__
            )
            return None
        now = self._clock.now()
        if (
            snapshot is None
            or not snapshot.fetched_at <= now < snapshot.expires_at
            or (now - snapshot.fetched_at).total_seconds() >= max_age
            or (scope.deadline is not None and now >= scope.deadline)
        ):
            return None
        section = snapshot.sections.get(f"{bound.package}:{hook.section}")
        if section is None:
            return None
        try:
            mapped = hook.resolve(request, section)
            if mapped is None:
                return None
            data = response.validate_python(mapped)
        except (ValidationError, ValueError):
            log.warning("tool.prefetch_schema_mismatch", tool=bound.spec.name)
            return None
        log.info("tool.served_from_prefetch", tool=bound.spec.name, package=bound.package)
        return await self._success(
            registered,
            request,
            RawResponse(data=_as_body(response, data)),
            0,
            started_at,
            scope,
            reconciling=False,
            observed_at=snapshot.fetched_at,
        )

    async def _attempts(
        self,
        bound: BoundOperation,
        handler: Callable[[BaseModel, OperationContext], Awaitable[OperationOutcome]],
        request: BaseModel,
        context: OperationContext,
        scope: CallScope,
    ) -> _Attempted:
        spec = bound.spec
        attempt = 0
        while True:
            attempt += 1
            outcome = await self._attempt(bound, handler, request, context, scope.deadline)
            if not isinstance(outcome, ToolError):
                return _Attempted(outcome, attempt)
            if spec.op_class.is_write:
                return _Attempted(_as_write_failure(outcome), attempt)
            if not outcome.retryable or attempt >= spec.retry.max_attempts:
                return _Attempted(outcome, attempt)
            delay = outcome.retry_after_s
            delay = spec.retry.delay_before(attempt + 1) if delay is None else delay
            remaining = _remaining_s(scope.deadline, self._clock.now())
            if remaining is not None and delay >= remaining:
                return _Attempted(outcome, attempt)
            log.info("tool.retry", tool=spec.name, attempt=attempt, category=outcome.category.value)
            await self._sleep(delay)

    async def _attempt(
        self,
        bound: BoundOperation,
        handler: Callable[[BaseModel, OperationContext], Awaitable[OperationOutcome]],
        request: BaseModel,
        context: OperationContext,
        deadline: datetime | None,
    ) -> OperationOutcome:
        timeout_s = bound.spec.timeout_s
        remaining = _remaining_s(deadline, self._clock.now())
        if remaining is not None:
            if remaining <= 0:
                return ToolError(ToolErrorCategory.TRANSIENT, message="deadline passed", sent=False)
            timeout_s = min(timeout_s, remaining)
        try:
            async with asyncio.timeout(timeout_s):
                return await handler(request, context)
        except TimeoutError:
            return ToolError(
                ToolErrorCategory.TRANSIENT, message=f"timed out after {timeout_s}s", sent=None
            )

    async def _success(
        self,
        registered: _Registered,
        request: BaseModel,
        raw: RawResponse,
        attempts: int,
        started_at: datetime,
        scope: CallScope,
        *,
        reconciling: bool,
        observed_at: datetime | None = None,
        from_turn: bool = False,
        remember_in_turn: int | None = None,
    ) -> ToolResult:
        """`remember_in_turn`: the turn-memo generation of a called READ to remember."""
        bound = registered.operation
        spec = bound.spec
        data: object = None
        if registered.response is not None:
            try:
                data = registered.response.validate_python(raw.data)
            except ValidationError as error:
                # A write the provider answered 2xx may well have happened: an unreadable
                # answer is an unknown outcome to reconcile, never a final
                # failure. A reconcile that cannot be read stays unknown in the ACT protocol.
                unreadable_write = spec.op_class.is_write and not reconciling
                mismatch = ToolError(
                    ToolErrorCategory.UNKNOWN_OUTCOME
                    if unreadable_write
                    else ToolErrorCategory.SCHEMA_MISMATCH,
                    message=f"{spec.name} response schema mismatch: "
                    f"{error.error_count()} validation errors",
                    evidence=raw.evidence if raw.evidence is not None else raw.data,
                    status_code=raw.status_code,
                    sent=True if unreadable_write else None,
                )
                return await self._failure(
                    spec.name, bound.package, request, mismatch, attempts, started_at, scope
                )
        finished_at = self._clock.now()
        evidence = Evidence(
            tool=spec.name,
            package=bound.package,
            request=request.model_dump(mode="json"),
            response=raw.evidence if raw.evidence is not None else raw.data,
            status_code=raw.status_code,
            attempts=attempts,
            started_at=started_at,
            finished_at=finished_at,
        )
        await self._evidence.record(evidence, scope)
        if (
            remember_in_turn is not None
            and self._turn_memo is not None
            and scope.turn_id is not None
        ):
            self._turn_memo.put(
                scope.turn_id,
                _memo_key(spec, request, scope),
                _as_body(registered.response, data),
                at=finished_at,
                generation=remember_in_turn,
            )
        log.info("tool.succeeded", tool=spec.name, attempts=attempts)
        return Success(
            data=to_value(data, omit_none=spec.absent_is_unknown),
            provenance=Provenance(
                tool=spec.name,
                package=bound.package,
                observed_at=observed_at or finished_at,
                from_prefetch=observed_at is not None and not from_turn,
                from_turn=from_turn,
            ),
            evidence=evidence,
        )

    async def _failure(
        self,
        name: str,
        package: str,
        request: Mapping[str, object] | BaseModel,
        error: ToolError,
        attempts: int,
        started_at: datetime,
        scope: CallScope,
    ) -> ToolResult:
        evidence = Evidence(
            tool=name,
            package=package,
            request=request.model_dump(mode="json")
            if isinstance(request, BaseModel)
            else to_value(dict(request)),
            response=error.evidence,
            status_code=error.status_code,
            attempts=attempts,
            started_at=started_at,
            finished_at=self._clock.now(),
            category=error.category,
            business_reason=error.business_reason if error.category.is_business else None,
        )
        await self._evidence.record(evidence, scope)
        log.info(
            "tool.failed",
            tool=name,
            attempts=attempts,
            category=error.category.value,
            business_reason=error.business_reason,
        )
        return Failure(
            category=error.category,
            business_reason=error.business_reason if error.category.is_business else None,
            retryable=error.retryable,
            message=error.message,
            evidence=evidence,
            reply_message=error.reply_message,
        )


def _note_undeclared(spec: OperationSpec, error: ToolError) -> None:
    """Log (never refuse) a business reason outside the operation's declared codes, so the
    declarations stay true. Nothing is checked when none are declared."""
    reason = error.business_reason
    if (
        reason is None
        or not error.category.is_business
        or not spec.business_errors
        or reason in spec.business_errors
    ):
        return
    log.warning("tool.undeclared_business_error", tool=spec.name, business_reason=reason)


def _validate_request(
    model: type[BaseModel], request: Mapping[str, object] | BaseModel
) -> BaseModel | ToolError:
    if isinstance(request, model):
        return request
    data = request.model_dump() if isinstance(request, BaseModel) else dict(request)
    try:
        return model.model_validate(data)
    except ValidationError as error:
        fields = ", ".join(".".join(str(p) for p in e["loc"]) for e in error.errors())
        return ToolError(ToolErrorCategory.INVALID_INPUT, message=f"invalid input: {fields}")


def _as_write_failure(error: ToolError) -> ToolError:
    """A write that may have reached the provider has an unknown outcome (ACT protocol)."""
    if error.category is ToolErrorCategory.TRANSIENT and error.sent is not False:
        return ToolError(
            ToolErrorCategory.UNKNOWN_OUTCOME,
            message=error.message,
            evidence=error.evidence,
            status_code=error.status_code,
            sent=error.sent,
            reply_message=error.reply_message,
        )
    return error


def _remaining_s(deadline: datetime | None, now: datetime) -> float | None:
    return None if deadline is None else (deadline - now).total_seconds()


def _memo_key(spec: OperationSpec, request: BaseModel, scope: CallScope) -> MemoKey:
    return (scope.case_id, spec.name, request_key(request))


def _as_body(response: TypeAdapter[object] | None, data: object) -> JsonValue:
    """A validated answer as the JSON body a call would have returned. A result served
    without a call is validated and recorded from this, like a live one, so its evidence is
    plain JSON the PII redactor can walk, never a model's repr."""
    if response is None or data is None:
        return None
    body: JsonValue = response.dump_python(data, mode="json", by_alias=True)
    return body
