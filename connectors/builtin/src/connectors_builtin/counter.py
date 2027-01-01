"""`engine.counter.*` over `CounterRepository` (generic: graphs choose namespaces)."""

from connectors_builtin.models import CounterIncrement, CounterSubject, CounterView
from engine.domain.clock import Clock
from engine.domain.counter import Counter
from engine.persistence.ports.uow import UnitOfWorkFactory
from engine.tools.sdk import RawResponse


class Counters:
    def __init__(self, uow_factory: UnitOfWorkFactory, *, clock: Clock, tenant_id: str) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._tenant_id = tenant_id

    async def get(self, request: CounterSubject) -> RawResponse:
        async with self._uow_factory() as uow:
            counter = await uow.counters.get(self._tenant_id, request.namespace, request.subject)
        return _view(counter)

    async def increment(self, request: CounterIncrement) -> RawResponse:
        async with self._uow_factory() as uow:
            counted = await uow.counters.increment(
                self._tenant_id,
                request.namespace,
                request.subject,
                event_ref=request.event_ref,
                window=request.window,
                now=self._clock.now(),
            )
            await uow.commit()
        return _view(counted.value)

    async def reset(self, request: CounterSubject) -> RawResponse:
        async with self._uow_factory() as uow:
            counter = await uow.counters.reset(
                self._tenant_id, request.namespace, request.subject, now=self._clock.now()
            )
            await uow.commit()
        return _view(counter)


def _view(counter: Counter | None) -> RawResponse:
    """A subject never counted reads as count 0 with no window (not an error)."""
    if counter is None:
        return RawResponse(data=CounterView(count=0).model_dump())
    view = CounterView(
        count=counter.count,
        window_started_at=counter.window_started_at,
        last_event_at=counter.last_event_at,
        last_event_ref=counter.last_event_ref,
    )
    return RawResponse(data=view.model_dump())
