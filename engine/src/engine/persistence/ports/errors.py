"""Persistence errors raised by repositories and units of work.

Duplicates on idempotent inserts are values (`Created | Existing`), not these exceptions.
"""

from engine.domain.errors import EngineError


class PersistenceError(EngineError):
    """Base class for persistence failures the caller is expected to handle."""


class ConcurrencyConflict(PersistenceError):
    """A version check failed: someone else changed the row since it was read."""


class LeaseLost(ConcurrencyConflict):
    """The caller no longer holds the lease (owner or version no longer match)."""


class NotFound(PersistenceError):
    """The addressed row does not exist."""


class AlreadyExists(PersistenceError):
    """A non-idempotent insert hit an existing key."""


class UnitOfWorkMisuse(EngineError):
    """A unit of work was used outside `async with`, or entered twice (a programmer error)."""
