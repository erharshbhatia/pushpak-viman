"""A repository port with no implementations, used to prove the completeness check fails (test-only)."""

from typing import Protocol


class GhostRepository(Protocol):
    async def get(self, key: str) -> str | None: ...
