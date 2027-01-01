"""The database handle held by the container (connectivity and lifecycle only)."""

from typing import Protocol


class Database(Protocol):
    """Owns the connection pool. Data access goes through units of work, never through this."""

    async def ping(self) -> None:
        """Run a trivial query; raises if the database is unreachable."""
        ...

    async def close(self) -> None:
        """Release pooled connections. Idempotent."""
        ...
