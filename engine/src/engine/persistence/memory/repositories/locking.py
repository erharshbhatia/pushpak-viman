"""Helpers shared by the memory repositories: collections and locking reads."""

from collections.abc import Hashable

from engine.persistence.memory.store import Collection, MemoryTransaction
from engine.persistence.ports.errors import ConcurrencyConflict


def lock_or_conflict[K: Hashable, V](
    transaction: MemoryTransaction, collection: Collection[K, V], key: K
) -> None:
    """Lock `key` (adopting its latest committed row) or raise `ConcurrencyConflict`.

    Postgres would wait for the other transaction and then decide; a memory transaction
    cannot wait, so a concurrent writer of the same key is reported as a conflict.
    """
    if not transaction.try_lock_latest(collection, key):
        raise ConcurrencyConflict(
            f"{collection.name} row {key!r} is locked by a concurrent unit of work"
        )
