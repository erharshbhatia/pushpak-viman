"""The mock's clock: a base clock plus an offset that `/_control/clock` moves forward.

The simulator passes the engine's `FrozenClock` as the base, so both share one time line.
"""

from datetime import datetime, timedelta

from engine.domain.clock import Clock


class MockClock:
    def __init__(self, base: Clock) -> None:
        self._base = base
        self._offset = timedelta()

    def now(self) -> datetime:
        return self._base.now() + self._offset

    def advance(self, delta: timedelta) -> datetime:
        if delta < timedelta():
            raise ValueError("the clock only moves forward")
        self._offset += delta
        return self.now()

    def reset(self) -> None:
        self._offset = timedelta()
