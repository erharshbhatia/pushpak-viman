"""`TransactionSource`: how a memory repository reaches its unit of work's transaction."""

from collections.abc import Callable

from engine.persistence.memory.store import MemoryTransaction

type TransactionSource = Callable[[], MemoryTransaction]
"""Returns the unit of work's transaction; raises `UnitOfWorkMisuse` once it has closed."""
