"""A traversal's export names its chat: the channel, the language, the platform session.
The messages the assistant couldn't handle are sent too, once each.
So are the mood signals messages showed, by name only."""

from datetime import timedelta

from engine.application.traversal_export import SETTLE, ExportSchedule, TraversalExporter
from engine.conversation.reading import Reading, Request, SentimentSignal
from engine.domain.traversal_export import (
    ExportedMood,
    TraversalExportHook,
    TraversalExportPage,
    UnhandledReason,
)
from tests.conversation.harness import ChatHarness


def _exporter(
    chat: ChatHarness, hook: TraversalExportHook, *, page_size: int = 100
) -> TraversalExporter:
    return TraversalExporter(
        hook,
        uow_factory=chat.uow_factory,
        graphs=chat.engine.runtime.graphs,
        clock=chat.clock,
        tenant_id="default",
        schedule=ExportSchedule(
            interval=timedelta(hours=1),
            retry_after=timedelta(minutes=5),
            timeout=timedelta(seconds=15),
            page_size=page_size,
        ),
    )


async def test_the_language_is_the_one_the_customer_writes_in(chat: ChatHarness) -> None:
    pages: list[TraversalExportPage] = []

    async def hook(page: TraversalExportPage) -> None:
        pages.append(page)

    await chat.start()
    await chat.say(
        "mujhe payment karni hai",
        reading=Reading(requests=[Request(intent="TOY_PAY", confidence=0.9)], language="hi"),
    )
    exporter = _exporter(chat, hook)
    chat.clock.advance(SETTLE)
    assert await exporter.send_due() == 1
    sent = pages[0].traversals[0]
    assert (sent.graph_id, sent.channel, sent.language) == ("toy_pay", "cli", "hi")


async def test_messages_the_assistant_could_not_handle_are_sent_once(chat: ChatHarness) -> None:
    pages: list[TraversalExportPage] = []

    async def hook(page: TraversalExportPage) -> None:
        pages.append(page)

    await chat.start()
    await chat.say("asdf", reading=Reading(language="en"))
    asked_at = chat.clock.now()
    chat.clock.advance(timedelta(seconds=1))
    await chat.say(
        "sell me a fridge",
        reading=Reading(requests=[Request(intent="other", confidence=0.9)], language="en"),
    )
    await chat.say(
        "pay my invoice",
        reading=Reading(requests=[Request(intent="TOY_PAY", confidence=0.9)], language="en"),
    )
    # Five turns to a page of one traversal: a second page is asked for only when it is full.
    exporter = _exporter(chat, hook, page_size=1)
    chat.clock.advance(SETTLE)
    while pages == [] or pages[-1].complete_until is None:
        await exporter.send_due()
    unhandled = [turn for page in pages for turn in page.unhandled]
    assert [(turn.reason, turn.received_at) for turn in unhandled] == [
        (UnhandledReason.NOT_UNDERSTOOD, asked_at),
        (UnhandledReason.CANNOT_HELP, asked_at + timedelta(seconds=1)),
    ]

    chat.clock.advance(timedelta(hours=1))
    await exporter.send_due()
    assert pages[-1].unhandled == ()


async def test_accepted_moods_are_sent_once_by_name(chat: ChatHarness) -> None:
    pages: list[TraversalExportPage] = []

    async def hook(page: TraversalExportPage) -> None:
        pages.append(page)

    def feeling(**signals: float) -> Reading:
        return Reading(
            requests=[Request(intent="TOY_PAY", confidence=0.9)],
            language="en",
            sentiment=[SentimentSignal(signal=s, confidence=c) for s, c in signals.items()],
        )

    await chat.start()
    await chat.say("this is wrong again", reading=feeling(frustration=0.9, dispute=0.8))
    upset_at = chat.clock.now()
    chat.clock.advance(timedelta(seconds=1))
    # Below the threshold, and no signal at all: neither is sent.
    await chat.say("hmm", reading=feeling(distress=0.1))
    await chat.say("pay my invoice", reading=feeling())
    exporter = _exporter(chat, hook)
    chat.clock.advance(SETTLE)
    # The traversal and the one mood.
    assert await exporter.send_due() == 2
    [mood] = pages[0].moods
    assert mood == ExportedMood(
        turn_session_id=mood.turn_session_id,
        channel="cli",
        received_at=upset_at,
        signals=("frustration", "dispute"),
    )

    chat.clock.advance(timedelta(hours=1))
    await exporter.send_due()
    assert pages[-1].moods == ()
