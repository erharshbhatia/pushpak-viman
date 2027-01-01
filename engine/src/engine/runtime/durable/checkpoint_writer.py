"""Writing one `Checkpoint` inside a unit of work: the checkpoint.

The traversal row is written first, fenced by lease owner and version (`LeaseLost` stops the
wake before anything else is written); then the visit, the wait, timers, consumed signals,
decisions, and a `HANDOFF`'s human task. Waits close before they open and timers cancel before
they are scheduled, so the one-wait and one-live-timer constraints hold at every statement.
"""

from datetime import datetime

from engine.domain.traversal import Traversal
from engine.persistence.ports.uow import UnitOfWork
from engine.runtime.checkpoints import Checkpoint


async def write_checkpoint(
    uow: UnitOfWork,
    checkpoint: Checkpoint,
    *,
    owner: str,
    expected_version: int,
    lease_until: datetime,
    now: datetime,
) -> Traversal:
    traversal = checkpoint.traversal
    saved = await uow.traversals.save_checkpoint(
        traversal, expected_version=expected_version, owner=owner, lease_until=lease_until
    )
    if checkpoint.visit is not None:
        await uow.node_visits.append(checkpoint.visit)
    effects = checkpoint.effects
    if effects.close_wait:
        await uow.waits.close(traversal.id)
        # A human wait that ends without a release (SLA breach, cancel) ends its task.
        await uow.human_tasks.cancel_active(traversal.id, now=now)
    for node_id, purpose in effects.cancel:
        await uow.timers.cancel_for(traversal.id, node_id=node_id, purpose=purpose, now=now)
    if effects.cancel_all_timers:
        await uow.timers.cancel_all(traversal.id, now=now)
    if effects.open_wait is not None:
        await uow.waits.open(effects.open_wait)
    if effects.create_task is not None:
        await uow.human_tasks.create(effects.create_task)
    for timer in effects.schedule:
        await uow.timers.schedule(timer)
    for signal_id in effects.consume:
        await uow.signals.mark_consumed(signal_id, visit_seq=traversal.last_visit_seq, now=now)
    for decision in effects.decisions:
        await uow.decisions.record(decision)
    return saved
