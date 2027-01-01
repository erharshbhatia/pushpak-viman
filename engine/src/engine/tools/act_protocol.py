"""The ACT protocol: every write records its intent before the call and is reconciled, never
blindly retried.

    begin(key) ─ Created ──────────────► call ─ Success ──────────────► CONFIRMED
         │                                  ├─ Failure(UNKNOWN_OUTCOME) ► UNKNOWN ─► reconcile
         │                                  └─ other Failure ───────────► FAILED
         ├─ Existing CONFIRMED / FAILED ─► the stored outcome, no call
         └─ Existing PENDING / UNKNOWN ──► reconcile (a crash, or an earlier unknown)

Reconcile: the operation's declared reconcile method (`Success` → CONFIRMED,
`Failure(NOT_FOUND)` → FAILED, anything else → still UNKNOWN); for a `WRITE_IDEMPOTENT`
operation without one, the same call again under the same key (the provider dedupes); for a
`WRITE_UNSAFE` operation, nothing: it stays UNKNOWN and the graph's `unknown` edge decides.
Each state change is committed in its own unit of work, so a crash between the call and its
record leaves `PENDING`, which a later visit reconciles instead of calling again, once the
call's timeout plus a margin has passed (before that the call may still be running:
`WriteInFlight`).
"""

import asyncio
from collections.abc import Mapping
from dataclasses import replace
from datetime import timedelta

from engine.domain.clock import Clock
from engine.domain.errors import WriteInFlight
from engine.domain.ids import IdGenerator
from engine.domain.tool_call import ToolCallOutcome, ToolCallRecord, ToolCallStatus, ToolOpClass
from engine.domain.traversal import TraversalId
from engine.domain.values import decode_value, encode_value
from engine.expr.unknown import Unknown
from engine.graph.tools import OpClass
from engine.observability.logging import get_logger
from engine.persistence.ports.errors import ConcurrencyConflict
from engine.persistence.ports.results import Created
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.tools.errors import ToolErrorCategory
from engine.tools.evidence_store import as_json, latency_ms
from engine.tools.gateway import ToolGateway
from engine.tools.redaction import PiiRedactor
from engine.tools.results import ActOutcome, ActStatus, CallScope, Failure, Success, ToolResult
from engine.tools.sdk import BoundOperation

log = get_logger(__name__)

_BEGIN_ATTEMPTS = 3
_STATUS = {
    ActStatus.CONFIRMED: ToolCallStatus.CONFIRMED,
    ActStatus.FAILED: ToolCallStatus.FAILED,
    ActStatus.UNKNOWN: ToolCallStatus.UNKNOWN,
}


class ActProtocol:
    def __init__(
        self,
        gateway: ToolGateway,
        uow_factory: UnitOfWorkFactory,
        *,
        clock: Clock,
        ids: IdGenerator,
        tenant_id: str,
        redactor: PiiRedactor | None = None,
        in_flight_margin: timedelta = timedelta(seconds=15),
    ) -> None:
        """`in_flight_margin` is added to an operation's timeout: a `PENDING` row younger than
        that may belong to a call still running, so it is not reconciled (`WriteInFlight`)."""
        self._in_flight_margin = in_flight_margin
        self._gateway = gateway
        self._uow_factory = uow_factory
        self._clock = clock
        self._ids = ids
        self._tenant_id = tenant_id
        self._redactor = redactor or PiiRedactor()

    async def perform(
        self, name: str, request: Mapping[str, object], scope: CallScope
    ) -> ActOutcome:
        """Run write `name` under `scope.idempotency_key` for the visit named by `scope`."""
        traversal_id = scope.traversal_id
        if scope.idempotency_key is None or traversal_id is None:
            raise ValueError("an ACT write needs an idempotency key and its traversal visit")
        bound = self._gateway.operation(name)
        if bound is None or not bound.spec.op_class.is_write:
            refused = await self._gateway.refuse(
                name, request, scope, message=f"{name} is not a write operation"
            )
            return ActOutcome(
                status=ActStatus.FAILED,
                tool_call_id=None,
                category=refused.category if isinstance(refused, Failure) else None,
                message=f"{name} is not a write operation",
            )
        intent = self._intent(
            bound, request, scope, TraversalId(traversal_id), scope.idempotency_key
        )
        begun = await self._begin(intent)
        if begun is None:
            return ActOutcome(
                status=ActStatus.UNKNOWN,
                tool_call_id=None,
                category=ToolErrorCategory.CONFLICT,
                message="another writer holds this idempotency key",
            )
        record, created = begun
        call_scope = replace(
            scope, idempotency_key=record.idempotency_key, tool_call_id=record.tool_call_id
        )
        if created:
            return await self._call(bound, request, record, call_scope)
        if record.status.is_settled:
            log.info("act.replayed", tool=name, tool_call_id=str(record.tool_call_id))
            return _replay(record, replayed=True)
        self._refuse_while_in_flight(bound, record)
        return await self._reconcile(bound, request, record, call_scope)

    def _refuse_while_in_flight(self, bound: BoundOperation, record: ToolCallRecord) -> None:
        """A `PENDING` row is a call whose outcome nobody recorded: a crash, or a call still
        running in a process whose lease lapsed. Reconciling the latter would settle a write
        the provider has not finished, so wait out timeout plus margin first."""
        if record.status is not ToolCallStatus.PENDING:
            return
        settled_by = record.started_at + timedelta(seconds=bound.spec.timeout_s)
        settled_by += self._in_flight_margin
        if self._clock.now() < settled_by:
            log.info("act.in_flight", tool=bound.spec.name, tool_call_id=str(record.tool_call_id))
            raise WriteInFlight(
                f"{bound.spec.name} for tool call {record.tool_call_id} may still be running; "
                f"retry after {settled_by.isoformat()}"
            )

    def _intent(
        self,
        bound: BoundOperation,
        request: Mapping[str, object],
        scope: CallScope,
        traversal_id: TraversalId,
        key: str,
    ) -> ToolCallRecord:
        if bound.spec.per_visit_key:
            key = f"{traversal_id}:{scope.visit_seq}:{key}"
        return ToolCallRecord(
            tool_call_id=self._ids.new(),
            tenant_id=self._tenant_id,
            traversal_id=traversal_id,
            visit_seq=scope.visit_seq or 0,
            node_id=scope.node_id or "",
            operation=bound.spec.name,
            op_class=ToolOpClass(bound.spec.op_class.value),
            # Namespaced by operation: two writes of one graph may reuse a key text.
            idempotency_key=f"{bound.spec.name}:{key}",
            status=ToolCallStatus.PENDING,
            request=self._redactor.redact(as_json(dict(request))),
            started_at=self._clock.now(),
        )

    async def _begin(self, intent: ToolCallRecord) -> tuple[ToolCallRecord, bool] | None:
        for _ in range(_BEGIN_ATTEMPTS):
            try:
                async with self._uow_factory() as uow:
                    begun = await uow.tool_calls.begin(intent)
                    await uow.commit()
                return begun.value, isinstance(begun, Created)
            except ConcurrencyConflict:
                await asyncio.sleep(0)
        return None

    async def _call(
        self,
        bound: BoundOperation,
        request: Mapping[str, object],
        record: ToolCallRecord,
        scope: CallScope,
    ) -> ActOutcome:
        result = await self._gateway.call(bound.spec.name, request, scope)
        if isinstance(result, Failure) and result.is_unknown_outcome:
            record = await self._settle(record, ActStatus.UNKNOWN, result, reconciled=False)
            if record.status.is_settled:
                return _replay(record)
            return await self._reconcile(bound, request, record, scope)
        status = ActStatus.CONFIRMED if isinstance(result, Success) else ActStatus.FAILED
        return _replay(await self._settle(record, status, result, reconciled=False))

    async def _reconcile(
        self,
        bound: BoundOperation,
        request: Mapping[str, object],
        record: ToolCallRecord,
        scope: CallScope,
    ) -> ActOutcome:
        spec = bound.spec
        if spec.reconcile is not None:
            result = await self._gateway.reconcile(spec.name, request, scope)
            if isinstance(result, Success):
                status = ActStatus.CONFIRMED
            elif result.category is ToolErrorCategory.NOT_FOUND:
                status = ActStatus.FAILED
            else:
                status = ActStatus.UNKNOWN
        elif spec.op_class is OpClass.WRITE_IDEMPOTENT:
            result = await self._gateway.call(spec.name, request, scope)
            if isinstance(result, Success):
                status = ActStatus.CONFIRMED
            elif result.is_unknown_outcome:
                status = ActStatus.UNKNOWN
            else:
                status = ActStatus.FAILED
        else:
            log.warning("act.unreconcilable", tool=spec.name, tool_call_id=str(record.tool_call_id))
            if record.status is ToolCallStatus.UNKNOWN:
                return _replay(record)
            return _replay(await self._mark_unknown_without_call(record))
        log.info("act.reconciled", tool=spec.name, status=status.value)
        return _replay(await self._settle(record, status, result, reconciled=True))

    async def _settle(
        self, record: ToolCallRecord, status: ActStatus, result: ToolResult, *, reconciled: bool
    ) -> ToolCallRecord:
        evidence = result.evidence
        saved = encode_value(result.data if isinstance(result, Success) else result.reply_message)
        if (
            saved is None
            and status is ActStatus.UNKNOWN
            and record.status is ToolCallStatus.UNKNOWN
        ):
            saved = record.result
        outcome = ToolCallOutcome(
            completed_at=evidence.finished_at,
            response=self._redactor.redact(as_json(evidence.response)),
            result=saved,
            error_category=None if isinstance(result, Success) else result.category.value,
            business_reason=None if isinstance(result, Success) else result.business_reason,
            attempts=evidence.attempts,
            latency_ms=latency_ms(evidence),
            reconciled=reconciled,
        )
        if status is ActStatus.FAILED and outcome.error_category is None:
            outcome = replace(outcome, error_category=ToolErrorCategory.UNKNOWN_OUTCOME.value)
        return await self._mark(record, _STATUS[status], outcome)

    async def _mark_unknown_without_call(self, record: ToolCallRecord) -> ToolCallRecord:
        outcome = ToolCallOutcome(
            completed_at=self._clock.now(),
            error_category=ToolErrorCategory.UNKNOWN_OUTCOME.value,
            attempts=0,
        )
        return await self._mark(record, ToolCallStatus.UNKNOWN, outcome)

    async def _mark(
        self, record: ToolCallRecord, status: ToolCallStatus, outcome: ToolCallOutcome
    ) -> ToolCallRecord:
        try:
            async with self._uow_factory() as uow:
                repository = uow.tool_calls
                if status is ToolCallStatus.CONFIRMED:
                    marked = await repository.mark_confirmed(record.tool_call_id, outcome)
                elif status is ToolCallStatus.FAILED:
                    marked = await repository.mark_failed(record.tool_call_id, outcome)
                else:
                    marked = await repository.mark_unknown(record.tool_call_id, outcome)
                await uow.commit()
                return marked
        except ConcurrencyConflict:
            # Someone settled it first (a concurrent visit of the same key): theirs stands.
            async with self._uow_factory() as uow:
                stored = await uow.tool_calls.get(record.tool_call_id)
            if stored is None:
                raise
            return stored


def _replay(record: ToolCallRecord, *, replayed: bool = False) -> ActOutcome:
    """The ACT outcome a stored row stands for (also for a row settled just now)."""
    status = {
        ToolCallStatus.CONFIRMED: ActStatus.CONFIRMED,
        ToolCallStatus.FAILED: ActStatus.FAILED,
    }.get(record.status, ActStatus.UNKNOWN)
    data = decode_value(record.result) if record.result is not None else None
    category = record.error_category
    return ActOutcome(
        status=status,
        tool_call_id=record.tool_call_id,
        data=data if status is ActStatus.CONFIRMED and not isinstance(data, Unknown) else None,
        category=_category(category),
        business_reason=record.business_reason,
        replayed=replayed,
        observed_at=record.completed_at,
        reply_message=data if status is not ActStatus.CONFIRMED and isinstance(data, str) else None,
    )


def _category(stored: str | None) -> ToolErrorCategory | None:
    try:
        return None if stored is None else ToolErrorCategory(stored)
    except ValueError:
        return None
