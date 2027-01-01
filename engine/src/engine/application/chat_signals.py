"""Tell the one connector that wants them about moods and guardrail hits
within seconds.

`rengine worker` runs it as a task of its own. It reads the turns that were already saved, so no
reply waits for it and a fault here changes nothing for the customer. Its position is kept in
memory: a new worker starts a day back, and two workers send the same signals twice, which the
receiver keeps once.
"""

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import datetime, timedelta
from uuid import UUID

from engine.application.traversal_export import exported_mood
from engine.conversation.plan import Decline
from engine.conversation.understanding import parse_understanding
from engine.conversation.wake_context import turn_session_id
from engine.domain.chat_signals import (
    ChatSignals,
    ChatSignalsHook,
    GuardrailHit,
    GuardrailHitKind,
)
from engine.domain.clock import Clock
from engine.domain.conversation import TurnRecord
from engine.domain.turn import TurnId
from engine.observability.logging import get_logger
from engine.persistence.ports.uow import UnitOfWork, UnitOfWorkFactory

log = get_logger(__name__)

LOOK_BACK = timedelta(days=1)
"""How far back a new worker starts."""
OVERLAP = timedelta(minutes=1)
"""Read again each time: a turn is stamped just before its save commits, so one can still appear
behind the newest."""
TIMEOUT_S = 15.0
RETRY_CAP_S = 300.0
PAGE_SIZE = 200
_FIRST = TurnId(UUID(int=0))


class ChatSignalSender:
    def __init__(
        self,
        hook: ChatSignalsHook,
        *,
        uow_factory: UnitOfWorkFactory,
        clock: Clock,
        tenant_id: str,
    ) -> None:
        self._hook = hook
        self._uow_factory = uow_factory
        self._clock = clock
        self._tenant_id = tenant_id
        self._read_until = clock.now() - LOOK_BACK
        self._sent: dict[TurnId, datetime] = {}
        """Turns dealt with that the next pass would read again."""

    async def run(self, *, interval_s: float, stop: asyncio.Event) -> None:
        """Send what is new every `interval_s` until `stop` is set; after a fault, wait twice as
        long each time (at most `RETRY_CAP_S`) and send it again."""
        wait_s = interval_s
        while not stop.is_set():
            try:
                await self.send_new()
                wait_s = interval_s
            except Exception as error:
                wait_s = min(wait_s * 2, max(RETRY_CAP_S, interval_s))
                log.warning("chat_signals.failed", error=type(error).__name__, retry_in_s=wait_s)
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=wait_s)

    async def send_new(self) -> None:
        """Send the signals of the turns saved since the last pass. Raises when the hook does; the
        next call then goes on from the page that was not taken."""
        now = self._clock.now()
        await self._send_pages(self._customer_turns, until=now)
        await self._send_pages(self._cleaned_replies, until=now)
        self._read_until = now
        self._sent = {turn: at for turn, at in self._sent.items() if at >= now - OVERLAP}

    async def _send_pages(self, read: "_ReadPage", *, until: datetime) -> None:
        after = (self._read_until - OVERLAP, _FIRST)
        while True:
            async with self._uow_factory() as uow:
                turns, signals = await read(uow, after, until)
            if signals.moods or signals.guardrail_hits:
                async with asyncio.timeout(TIMEOUT_S):
                    await self._hook(signals)
                log.info(
                    "chat_signals.sent",
                    moods=len(signals.moods),
                    guardrail_hits=len(signals.guardrail_hits),
                )
            self._sent.update((turn.turn_id, _saved_at(turn)) for turn in turns)
            if len(turns) < PAGE_SIZE:
                return
            after = (_saved_at(turns[-1]), turns[-1].turn_id)

    async def _customer_turns(
        self, uow: UnitOfWork, after: tuple[datetime, TurnId], until: datetime
    ) -> tuple[list[TurnRecord], ChatSignals]:
        turns = await uow.turns.list_processed(
            self._tenant_id, after=after, until=until, limit=PAGE_SIZE
        )
        new = [turn for turn in turns if turn.turn_id not in self._sent]
        return turns, ChatSignals(
            moods=tuple(mood for turn in new if (mood := exported_mood(turn)) is not None),
            guardrail_hits=tuple(hit for turn in new if (hit := _declined(turn)) is not None),
        )

    async def _cleaned_replies(
        self, uow: UnitOfWork, after: tuple[datetime, TurnId], until: datetime
    ) -> tuple[list[TurnRecord], ChatSignals]:
        turns = await uow.turns.list_cleaned(
            self._tenant_id, after=after, until=until, limit=PAGE_SIZE
        )
        hits: list[GuardrailHit] = []
        for turn in turns:
            if turn.turn_id not in self._sent:
                # A reply does not carry the platform's session; the message before it does.
                asked = await uow.turns.last_inbound(turn.conversation_id, until=turn.created_at)
                hits.extend(_hidden(turn, turn_session_id(asked, turn.conversation_id)))
        return turns, ChatSignals(guardrail_hits=tuple(hits))


type _ReadPage = Callable[
    [UnitOfWork, tuple[datetime, TurnId], datetime],
    Awaitable[tuple[list[TurnRecord], ChatSignals]],
]
"""One page of turns after a position and up to a time, with the signals of the new ones."""


def _saved_at(turn: TurnRecord) -> datetime:
    """What a page is sorted by: a reply is never `processed`."""
    return turn.processed_at or turn.created_at


def _declined(turn: TurnRecord) -> GuardrailHit | None:
    understanding = parse_understanding(turn.understanding)
    if understanding is None or understanding.plan is None:
        return None
    action = understanding.plan.action
    if not isinstance(action, Decline):
        return None
    return GuardrailHit(
        hit_id=UUID(understanding.replies[0]) if understanding.replies else turn.turn_id,
        turn_session_id=turn_session_id(turn, turn.conversation_id),
        channel=turn.channel,
        at=turn.created_at,
        kind=GuardrailHitKind.ABUSE if action.topic is None else GuardrailHitKind.RESTRICTED,
        name=action.topic,
        policy_version=action.policy_version,
    )


def _hidden(turn: TurnRecord, session_id: str | None) -> list[GuardrailHit]:
    hidden = turn.content.get("hidden")
    if not isinstance(hidden, dict):
        return []
    return [
        GuardrailHit(
            hit_id=turn.turn_id,
            turn_session_id=session_id,
            channel=turn.channel,
            at=turn.created_at,
            kind=GuardrailHitKind.HIDDEN,
            name=name,
            count=count,
        )
        for name, count in hidden.items()
        if isinstance(count, int)
    ]
