"""Root of the engine's exception hierarchy.

Exceptions are for programmer errors and infrastructure faults; integration edges return
typed values instead.
"""


class EngineError(Exception):
    """Base class for every exception the engine raises on purpose."""


class WriteInFlight(EngineError):
    """A write's intent is recorded and its call may still be running (in this or another
    process): the ACT protocol neither reconciles nor repeats it yet. The wake
    ends without a checkpoint; recovery retries once the call's timeout plus a margin passed."""
