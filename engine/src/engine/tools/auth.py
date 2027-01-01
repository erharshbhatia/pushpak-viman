"""Service authentication for connectors: the `AuthProvider` port and a cached token helper.

`CachedTokenProvider` keeps one bearer token, refreshes it ahead of expiry (at
`refresh_at` of its lifetime, 80 % by default), and makes concurrent callers share a single
refresh (single-flight): 50 calls arriving at expiry cause exactly one token request.
The connector supplies the `TokenFetcher` (e.g. a call to a secret-key endpoint).
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from engine.domain.clock import Clock
from engine.tools.errors import ToolError


class AuthProvider(Protocol):
    async def headers(self) -> Mapping[str, str] | ToolError:
        """Headers that authenticate one request, or why none can be had."""
        ...

    async def invalidate(self, headers: Mapping[str, str]) -> None:
        """The provider rejected these credentials (401); the next `headers()` refreshes."""
        ...


class NoAuth:
    async def headers(self) -> Mapping[str, str] | ToolError:
        return {}

    async def invalidate(self, headers: Mapping[str, str]) -> None:
        return None


@dataclass(frozen=True, slots=True)
class Token:
    value: str
    lifetime: timedelta


type TokenFetcher = Callable[[], Awaitable[Token | ToolError]]


class CachedTokenProvider:
    """Bearer-token `AuthProvider` with ahead-of-expiry, single-flight refresh."""

    def __init__(self, fetch: TokenFetcher, *, clock: Clock, refresh_at: float = 0.8) -> None:
        if not 0 < refresh_at <= 1:
            raise ValueError("refresh_at must be in (0, 1]")
        self._fetch = fetch
        self._clock = clock
        self._refresh_at = refresh_at
        self._token: str | None = None
        self._refresh_after: datetime | None = None
        self._lock = asyncio.Lock()
        self.refreshes = 0
        """How many tokens were fetched (observable in tests and logs)."""

    async def headers(self) -> Mapping[str, str] | ToolError:
        token = await self._current()
        if isinstance(token, ToolError):
            return token
        return {"Authorization": f"Bearer {token}"}

    async def invalidate(self, headers: Mapping[str, str]) -> None:
        rejected = headers.get("Authorization", "").removeprefix("Bearer ")
        async with self._lock:
            if rejected == self._token:
                self._token = None
                self._refresh_after = None

    async def _current(self) -> str | ToolError:
        if self._fresh():
            assert self._token is not None
            return self._token
        async with self._lock:
            if self._fresh():  # another caller refreshed while we waited
                assert self._token is not None
                return self._token
            fetched = await self._fetch()
            if isinstance(fetched, ToolError):
                return fetched
            self.refreshes += 1
            self._token = fetched.value
            self._refresh_after = self._clock.now() + fetched.lifetime * self._refresh_at
            return fetched.value

    def _fresh(self) -> bool:
        return (
            self._token is not None
            and self._refresh_after is not None
            and self._clock.now() < self._refresh_after
        )
