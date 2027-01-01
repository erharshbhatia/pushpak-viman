"""Committed state shared by the memory units of work of one container.

Rows must be immutable (frozen dataclasses or frozen Pydantic models): a write stores a new
object, so "has this row changed?" is an identity check.
"""

from collections.abc import Hashable
from dataclasses import dataclass
from typing import cast

from engine.persistence.ports.errors import ConcurrencyConflict

type Rows = dict[Hashable, object]

_MISSING = object()


@dataclass(frozen=True, slots=True)
class Collection[K: Hashable, V]:
    """A typed handle to one named collection (the memory twin of a table)."""

    name: str


class MemoryStore:
    """In-memory database. Implements the `Database` port (nothing to ping or close)."""

    def __init__(self) -> None:
        self._committed: dict[str, Rows] = {}
        self._locks: dict[tuple[str, Hashable], object] = {}

    async def ping(self) -> None:
        return None

    async def close(self) -> None:
        return None

    def committed_rows(self, name: str) -> Rows:
        """The latest committed rows of a collection (a copy; what a locking read sees)."""
        return dict(self._committed.get(name, {}))

    def try_lock(self, name: str, key: Hashable, holder: object) -> bool:
        """Lock one row for `holder` (a live transaction); False if another holder has it.

        Emulates Postgres row locks (`FOR UPDATE`, conditional `UPDATE`, unique-index waits).
        Postgres would block and then re-check; a memory transaction cannot block, so repositories
        treat a held lock as the outcome Postgres reaches after the wait (skipped claim, lease held,
        conflict).
        """
        current = self._locks.get((name, key))
        if current is not None and current is not holder:
            return False
        self._locks[(name, key)] = holder
        return True

    def release_locks(self, holder: object) -> None:
        for lock_key in [k for k, v in self._locks.items() if v is holder]:
            del self._locks[lock_key]

    def snapshot(self) -> dict[str, Rows]:
        """Shallow copies of every collection: a consistent view as of now."""
        return {name: dict(rows) for name, rows in self._committed.items()}

    def apply(self, *, base: dict[str, Rows], working: dict[str, Rows]) -> None:
        """Merge a transaction's changes, first-committer-wins at row level.

        A row the transaction changed must be unchanged in the store since `base` was taken;
        otherwise nothing is applied and `ConcurrencyConflict` is raised.
        """
        changes: list[tuple[Rows, Hashable, object]] = []
        for name, rows in working.items():
            before = base.get(name, {})
            committed = self._committed.setdefault(name, {})
            for key in before.keys() | rows.keys():
                after = rows.get(key, _MISSING)
                if after is before.get(key, _MISSING):
                    continue
                if committed.get(key, _MISSING) is not before.get(key, _MISSING):
                    raise ConcurrencyConflict(f"row {key!r} in {name!r} changed concurrently")
                changes.append((committed, key, after))
        for committed, key, after in changes:
            if after is _MISSING:
                committed.pop(key, None)
            else:
                committed[key] = after


class MemoryTransaction:
    """One transaction's view: the snapshot taken on enter plus this transaction's writes."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store
        self._base = store.snapshot()
        self._working: dict[str, Rows] = {}

    def rows[K: Hashable, V](self, collection: Collection[K, V]) -> dict[K, V]:
        """The mutable working copy of `collection` (copy-on-first-access)."""
        working = self._working.get(collection.name)
        if working is None:
            working = dict(self._base.setdefault(collection.name, {}))
            self._working[collection.name] = working
        return cast(dict[K, V], working)

    def committed_rows[K: Hashable, V](self, collection: Collection[K, V]) -> dict[K, V]:
        """Latest committed rows (not this transaction's snapshot), for locking scans."""
        return cast(dict[K, V], self._store.committed_rows(collection.name))

    def latest_rows[K: Hashable, V](self, collection: Collection[K, V]) -> dict[K, V]:
        """Committed rows as of now overlaid with this transaction's own writes.

        What a Postgres statement sees under READ COMMITTED; repositories whose contract is
        written against Postgres statement semantics read through this.
        """
        rows = self._store.committed_rows(collection.name)
        working = self._working.get(collection.name)
        if working is None:
            return cast(dict[K, V], rows)
        base = self._base.get(collection.name, {})
        for key in base.keys() | working.keys():
            mine = working.get(key, _MISSING)
            if mine is base.get(key, _MISSING):
                continue
            if mine is _MISSING:
                rows.pop(key, None)
            else:
                rows[key] = mine
        return cast(dict[K, V], rows)

    def try_lock_latest[K: Hashable, V](self, collection: Collection[K, V], key: K) -> bool:
        """Lock `key` and adopt its latest committed version (like `SELECT … FOR UPDATE`).

        Afterwards `rows(collection)[key]` is the committed row (or this transaction's own
        write of it), and committing a change to it cannot conflict. Returns False, changing
        nothing, when another live transaction holds the lock.
        """
        if not self._store.try_lock(collection.name, key, self):
            return False
        working = self.rows(collection)
        base = self._base.setdefault(collection.name, {})
        committed = self._store.committed_rows(collection.name).get(key, _MISSING)
        if working.get(key, _MISSING) is base.get(key, _MISSING):
            if committed is _MISSING:
                working.pop(key, None)
            else:
                working[key] = cast(V, committed)
        if committed is _MISSING:
            base.pop(key, None)
        else:
            base[key] = committed
        return True

    def commit(self) -> None:
        try:
            self._store.apply(base=self._base, working=self._working)
        finally:
            self.release()

    def release(self) -> None:
        """Release this transaction's row locks (commit, rollback, or unit-of-work exit)."""
        self._store.release_locks(self)

    def restart(self) -> "MemoryTransaction":
        """A fresh transaction on the same store (after commit or rollback)."""
        self.release()
        return MemoryTransaction(self._store)
