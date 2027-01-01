"""Injected, time-ordered identifiers: UUIDv7 (RFC 9562)."""

import random
import secrets
from collections.abc import Callable
from typing import Protocol
from uuid import UUID

from engine.domain.clock import Clock

_RAND_A_BITS = 12
_RAND_B_BITS = 62
_MAX_SEQ = (1 << _RAND_A_BITS) - 1


class IdGenerator(Protocol):
    """Produces new unique identifiers. Implementations are injected via the container."""

    def new(self) -> UUID: ...


class UuidV7Generator:
    """UUIDv7 from the injected clock's millisecond timestamp.

    Monotonic within one generator: ids created in the same millisecond (or while the clock
    stands still, e.g. a FrozenClock) use `rand_a` as a counter (RFC 9562 §6.2 method 1), so
    they still sort in creation order.
    """

    def __init__(self, clock: Clock, *, entropy: Callable[[int], int] = secrets.randbits) -> None:
        self._clock = clock
        self._entropy = entropy
        self._last_ms = -1
        self._seq = 0

    def new(self) -> UUID:
        unix_ms = int(self._clock.now().timestamp() * 1000)
        if unix_ms <= self._last_ms:
            unix_ms = self._last_ms
            self._seq += 1
            if self._seq > _MAX_SEQ:
                unix_ms += 1
                self._seq = self._entropy(_RAND_A_BITS - 1)
        else:
            # Start each millisecond in the lower half so the counter has room to grow.
            self._seq = self._entropy(_RAND_A_BITS - 1)
        self._last_ms = unix_ms
        return _uuid7(unix_ms, self._seq, self._entropy(_RAND_B_BITS))


def seeded_id_generator(clock: Clock, *, seed: int) -> UuidV7Generator:
    """A deterministic UUIDv7 generator for tests: same clock + same seed → same ids."""
    rng = random.Random(seed)  # determinism, not security, is the point here
    return UuidV7Generator(clock, entropy=rng.getrandbits)


def _uuid7(unix_ms: int, rand_a: int, rand_b: int) -> UUID:
    value = (unix_ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76
    value |= (rand_a & _MAX_SEQ) << 64
    value |= 0b10 << 62
    value |= rand_b & ((1 << _RAND_B_BITS) - 1)
    return UUID(int=value)
