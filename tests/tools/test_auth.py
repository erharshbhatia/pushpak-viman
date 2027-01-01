"""Cached service tokens: refresh at 80 % of life, single-flight refresh."""

import asyncio
from datetime import timedelta

from engine.domain.clock import FrozenClock
from engine.tools.auth import CachedTokenProvider, Token
from engine.tools.errors import ToolError, ToolErrorCategory


class Issuer:
    def __init__(self) -> None:
        self.issued = 0

    async def __call__(self) -> Token | ToolError:
        self.issued += 1
        await asyncio.sleep(0.01)  # let concurrent callers pile up behind the refresh
        return Token(f"t{self.issued}", timedelta(seconds=1800))


async def test_fifty_concurrent_calls_at_expiry_refresh_once(frozen_clock: FrozenClock) -> None:
    issuer = Issuer()
    provider = CachedTokenProvider(issuer, clock=frozen_clock)
    assert await provider.headers() == {"Authorization": "Bearer t1"}
    frozen_clock.advance(timedelta(seconds=1800))
    results = await asyncio.gather(*(provider.headers() for _ in range(50)))
    assert issuer.issued == 2
    assert {str(r) for r in results} == {str({"Authorization": "Bearer t2"})}


async def test_refreshes_at_eighty_percent_of_lifetime(frozen_clock: FrozenClock) -> None:
    issuer = Issuer()
    provider = CachedTokenProvider(issuer, clock=frozen_clock)
    await provider.headers()
    frozen_clock.advance(timedelta(seconds=1439))
    await provider.headers()
    assert issuer.issued == 1
    frozen_clock.advance(timedelta(seconds=1))
    await provider.headers()
    assert issuer.issued == 2


async def test_invalidate_forces_a_refresh_only_for_the_rejected_token(
    frozen_clock: FrozenClock,
) -> None:
    issuer = Issuer()
    provider = CachedTokenProvider(issuer, clock=frozen_clock)
    await provider.headers()
    await provider.invalidate({"Authorization": "Bearer stale"})
    await provider.headers()
    assert issuer.issued == 1
    await provider.invalidate({"Authorization": "Bearer t1"})
    assert await provider.headers() == {"Authorization": "Bearer t2"}


async def test_fetch_failure_is_returned_not_cached(frozen_clock: FrozenClock) -> None:
    calls = 0

    async def failing() -> Token | ToolError:
        nonlocal calls
        calls += 1
        return ToolError(ToolErrorCategory.AUTH, message="bad client")

    provider = CachedTokenProvider(failing, clock=frozen_clock)
    assert isinstance(await provider.headers(), ToolError)
    assert isinstance(await provider.headers(), ToolError)
    assert calls == 2
