"""`GraphChangeNotifier` for one process: an `asyncio.Event`."""

import asyncio


class MemoryGraphChangeNotifier:
    def __init__(self) -> None:
        self._event = asyncio.Event()

    async def listen(self) -> None:
        return None  # one process: an announcement is kept until the next wait

    async def notify(self) -> None:
        self._event.set()

    async def wait(self, *, timeout_s: float) -> bool:
        if not self._event.is_set():
            try:
                await asyncio.wait_for(self._event.wait(), timeout=timeout_s)
            except TimeoutError:
                return False
        self._event.clear()
        return True

    async def close(self) -> None:
        return None
