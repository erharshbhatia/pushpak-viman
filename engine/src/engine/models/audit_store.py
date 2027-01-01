"""`RepositoryModelCallRecorder`: model-call audit rows through `ModelCallRepository`.

Each record is written in its own unit of work, so a failed or rolled-back checkpoint never
loses the record of a call that was already paid for. A storage fault is logged
and swallowed: the model result is already in hand and must still reach the caller.
"""

from engine.domain.clock import Clock
from engine.domain.ids import IdGenerator
from engine.domain.model_call import ModelCall
from engine.models.audit import ModelCallRecord
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWorkFactory

log = get_logger(__name__)

IMPLICIT_CACHE_WRITE_TOKENS = 0
"""Gemini's implicit caching reports cache reads only; nothing is written explicitly."""


class RepositoryModelCallRecorder:
    """Implements `ModelCallRecorder` over a unit-of-work factory."""

    def __init__(self, *, uow_factory: UnitOfWorkFactory, ids: IdGenerator, clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._ids = ids
        self._clock = clock

    async def record(self, record: ModelCallRecord) -> None:
        if record.scope.is_authoring:
            # A builder authoring call (translation) is not customer traffic and has
            # no owner row; it is logged so its cost stays visible.
            log.info(
                "model_call.authoring",
                purpose=record.scope.purpose.value,
                author=record.scope.author,
                model=record.model_id,
                input_tokens=record.usage.input_tokens,
                output_tokens=record.usage.output_tokens,
                latency_ms=record.latency_ms,
                stop_reason=record.stop_reason,
            )
            return
        call = to_model_call(record, ids=self._ids, clock=self._clock)
        try:
            async with self._uow_factory() as uow:
                await uow.model_calls.record(call)
                await uow.commit()
        except Exception:
            # The call already happened and its result must reach the caller (ModelCallRecorder
            # contract); losing one audit row is logged loudly instead.
            log.exception(
                "model_call.record_failed",
                model_call_id=str(call.model_call_id),
                traversal_id=str(call.traversal_id) if call.traversal_id else None,
                conversation_id=str(call.conversation_id) if call.conversation_id else None,
                purpose=call.purpose.value,
            )


def to_model_call(record: ModelCallRecord, *, ids: IdGenerator, clock: Clock) -> ModelCall:
    """Map an adapter's record to the `model_call` row."""
    scope = record.scope
    return ModelCall(
        model_call_id=ids.new(),
        tenant_id=scope.tenant_id,
        traversal_id=scope.traversal_id,
        visit_seq=scope.visit_seq,
        conversation_id=scope.conversation_id,
        turn_id=scope.turn_id,
        purpose=scope.purpose,
        tier=record.tier.value,
        model=record.model_id,
        prompt_ref=scope.prompt_ref,
        input_tokens=record.usage.input_tokens,
        output_tokens=record.usage.output_tokens,
        cache_read_tokens=record.usage.cached_tokens,
        cache_write_tokens=IMPLICIT_CACHE_WRITE_TOKENS,
        latency_ms=record.latency_ms,
        stop_reason=record.stop_reason,
        request=dict(record.request),
        response=dict(record.response),
        created_at=clock.now(),
    )
