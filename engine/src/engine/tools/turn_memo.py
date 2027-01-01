"""Results of READ operations, remembered while one turn is handled.

One customer message can start a graph, resume another, and enter shared subgraphs; each
may read the same thing. The memo answers the repeat from memory. It lives in the process
and is keyed by the turn, so nothing is stored: a turn that continues in another process
simply calls again. Any write in the turn empties it. A result is never served once it is
older than `max_age`, and a turn idle for that long is dropped at the next `put` or `start`.
"""

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import BaseModel

from engine.domain.case import CaseId
from engine.domain.turn import TurnId
from engine.domain.values import JsonValue


def request_key(request: BaseModel) -> str:
    """A stable fingerprint of a validated request."""
    canonical = json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


type MemoKey = tuple[CaseId | None, str, str]
"""(case, operation, request fingerprint): one turn may touch two cases."""


@dataclass(frozen=True, slots=True)
class Remembered:
    data: JsonValue
    """The response as JSON, so a reuse is validated and recorded like a live answer."""
    observed_at: datetime


@dataclass(slots=True)
class _Turn:
    touched_at: datetime
    generation: int = 0
    results: dict[MemoKey, Remembered] = field(default_factory=dict)


class TurnMemo:
    """READ results of the turns this process is handling, bounded in turns and in age.

    A read about to call takes `start(...)`'s generation and hands it back to `put`; a write
    in the turn (`forget`) moves the generation on, so a read that was in flight across the
    write cannot store what it saw before it. Used from the event loop only."""

    def __init__(self, *, max_turns: int = 512, max_age: timedelta = timedelta(minutes=2)) -> None:
        self._max_turns = max_turns
        self._max_age = max_age
        """A bound on reuse when a turn runs long; well above a turn's time budget."""
        self._turns: OrderedDict[TurnId, _Turn] = OrderedDict()

    def __len__(self) -> int:
        """The number of turns held."""
        return len(self._turns)

    def get(self, turn_id: TurnId, key: MemoKey, *, now: datetime) -> Remembered | None:
        turn = self._turns.get(turn_id)
        held = turn.results.get(key) if turn is not None else None
        if held is None or not held.observed_at <= now < held.observed_at + self._max_age:
            return None
        return held

    def start(self, turn_id: TurnId, *, now: datetime) -> int:
        """The generation a read about to call must hand to `put`."""
        return self._touch(turn_id, now).generation

    def put(
        self,
        turn_id: TurnId,
        key: MemoKey,
        data: JsonValue,
        *,
        at: datetime,
        generation: int,
    ) -> None:
        """Remember `data` unless a write in the turn (or eviction) came after `start`."""
        turn = self._turns.get(turn_id)
        if turn is None or turn.generation != generation:
            return
        self._touch(turn_id, at).results[key] = Remembered(data, at)

    def forget(self, turn_id: TurnId) -> None:
        turn = self._turns.get(turn_id)
        if turn is not None:
            turn.results.clear()
            turn.generation += 1

    def _touch(self, turn_id: TurnId, now: datetime) -> _Turn:
        while self._turns:
            oldest_id, oldest = next(iter(self._turns.items()))
            if oldest_id == turn_id or oldest.touched_at + self._max_age > now:
                break
            self._turns.popitem(last=False)
        turn = self._turns.get(turn_id)
        if turn is None:
            turn = self._turns[turn_id] = _Turn(touched_at=now)
        turn.touched_at = max(turn.touched_at, now)
        self._turns.move_to_end(turn_id)
        while len(self._turns) > self._max_turns:
            self._turns.popitem(last=False)
        return turn
