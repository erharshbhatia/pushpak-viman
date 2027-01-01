"""The opted-in voice route through a pinned handoff graph and conversation rules."""

import shutil
from pathlib import Path
from uuid import uuid4

import pytest

from engine.conversation.payloads import intent_payload
from engine.conversation.reading import Control, Reading, Request
from engine.conversation.turn_gateway import InboundMessage
from engine.domain.clock import FrozenClock
from engine.domain.contact import ContactChannel
from engine.domain.ids import IdGenerator
from tests.conversation.harness import GRAPHS, chat_harness, choice, texts

GRAPH = "toy_voice_handoff@1"
VOICE_GRAPHS = Path(__file__).parent / "fixtures" / "voice_graphs"


def voice_message(
    text: str | None = None, *, button: str | None = None, call_id: str = "room-one"
) -> InboundMessage:
    message_id = str(uuid4())
    return InboundMessage(
        channel="voice",
        contact_channel=ContactChannel.VOICE,
        user_key="445550000001",
        channel_msg_id=message_id,
        text=text,
        button=button,
        metadata={
            "channel": ContactChannel.VOICE,
            "callId": call_id,
            "messageId": message_id,
            "userId": "00000000-0000-4000-8000-000000000001",
        },
    )


async def test_voice_help_offers_regular_topics_when_pinned_handoff_is_active(
    tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    shutil.copytree(VOICE_GRAPHS / "toy_voice_handoff", graphs / "toy_voice_handoff")
    regular = graphs / "toy_explain" / "graph.yaml"
    regular.write_text(
        regular.read_text()
        .replace("channels: [CLI]", "channels: [CLI, VOICE]")
        .replace("    buttons: [menu.toy_explain]\n", "")
    )

    async with chat_harness(
        frozen_clock, seeded_ids, graphs_dir=graphs, voice_handoff_graph=GRAPH
    ) as chat:
        chat.reader.readings.append(Reading(control=Control.HELP))
        reply = await chat.engine.handle_turn(voice_message("What can you help with?"))

    assert {option.payload for message in reply.messages for option in message.choices} == {
        intent_payload("TOY_EXPLAIN")
    }


@pytest.mark.parametrize("known_topic", [False, True])
async def test_caller_request_routes_or_asks_for_the_team(
    known_topic: bool, tmp_path: Path, frozen_clock: FrozenClock, seeded_ids: IdGenerator
) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    shutil.copytree(VOICE_GRAPHS / "toy_voice_handoff", graphs / "toy_voice_handoff")
    async with chat_harness(
        frozen_clock,
        seeded_ids,
        graphs_dir=graphs,
        voice_handoff_graph=GRAPH,
        voice_handoff_routes={"TOY_PAY": "FINANCE"},
    ) as chat:
        requests = [Request(intent="TOY_PAY", confidence=0.97)] if known_topic else []
        chat.reader.readings.append(Reading(control=Control.HUMAN, requests=requests))
        reply = await chat.engine.handle_turn(voice_message("I want to talk to a person"))
        assert reply.understanding is not None
        assert reply.understanding.rule == "control.voice_handoff"
        assert "VOICE_AGENT_ROUTING" not in {
            intent.intent for intent in chat.reader.requests[-1].input.intents
        }

        if not known_topic:
            assert all(message.voice_transfer_to is None for message in reply.messages)
            previous = reply.understanding.target_traversal_id
            chat.reader.readings.append(Reading(control=Control.HUMAN))
            reply = await chat.engine.handle_turn(
                voice_message("I want to talk to a person", call_id="room-two")
            )
            assert reply.understanding is not None
            assert reply.understanding.target_traversal_id != previous
            team = choice(reply.messages, "GPU instances")
            reply = await chat.engine.handle_turn(voice_message(button=team, call_id="room-two"))

        assert [message.voice_transfer_to for message in reply.messages] == [
            "FINANCE" if known_topic else "PLATFORM"
        ]
        assert reply.messages[0].voice_transfer_turn_id == reply.turn_id
        assert not reply.messages[0].end_call

        chat.reader.readings.append(Reading(control=Control.HUMAN))
        redial = await chat.engine.handle_turn(
            voice_message("I want to talk to a person", call_id="room-three")
        )
        assert redial.understanding is not None
        assert redial.understanding.rule == "control.voice_handoff"
        assert choice(redial.messages, "Invoices and credits")

        chat.reader.readings.append(Reading(control=Control.HUMAN))
        chat_reply = await chat.say("I want to talk to a person")
        assert chat_reply.understanding is not None
        assert chat_reply.understanding.rule == "control.human_unavailable"


@pytest.mark.parametrize(
    ("channel", "pinned", "handler", "expected"),
    [
        (ContactChannel.VOICE, True, "placeholder", "control.voice_handoff"),
        (ContactChannel.VOICE, True, "transfer", "control.human_passed"),
        (ContactChannel.VOICE, True, "task", "control.human_passed"),
        (ContactChannel.VOICE, False, "placeholder", "control.human_passed"),
        (ContactChannel.WEB, True, "placeholder", "control.human_passed"),
    ],
)
async def test_person_request_during_a_workflow_with_its_own_handler(
    tmp_path: Path,
    frozen_clock: FrozenClock,
    seeded_ids: IdGenerator,
    channel: ContactChannel,
    pinned: bool,
    handler: str,
    expected: str,
) -> None:
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    shutil.copytree(VOICE_GRAPHS / "toy_voice_handoff", graphs / "toy_voice_handoff")
    # Like a workflow with a placeholder handler, toy_explain's default node only says a line.
    root = graphs / "toy_explain" / "graph.yaml"
    source = root.read_text().replace("channels: [CLI]", "channels: [CLI, VOICE, WEB]")
    if handler != "placeholder":
        transfer = "    voice_transfer_to: FINANCE\n" if handler == "transfer" else ""
        source = source.replace(
            "  to_person:\n    type: RESPOND\n    message: person\n    edges: {next: with_person}",
            "  to_person:\n"
            "    type: HANDOFF\n"
            "    queue: support\n"
            "    reason_codes: \"['CUSTOMER_REQUEST']\"\n"
            "    summary: person\n"
            "    customer_message: person\n"
            f"{transfer}"
            "    edges: {release: with_person, sla_breach: with_person}",
        )
    root.write_text(source)

    def message(text: str | None = None, *, button: str | None = None) -> InboundMessage:
        if channel is ContactChannel.VOICE:
            return voice_message(text, button=button)
        return InboundMessage(
            channel="webchat",
            contact_channel=channel,
            user_key="web-test-user",
            channel_msg_id=str(uuid4()),
            text=text,
            button=button,
        )

    async with chat_harness(
        frozen_clock, seeded_ids, graphs_dir=graphs, voice_handoff_graph=GRAPH if pinned else None
    ) as chat:
        # The placeholder workflow is active before the person request.
        started = await chat.engine.handle_turn(message(button=intent_payload("TOY_EXPLAIN")))
        assert "Is that clear?" in texts(started.messages)

        chat.reader.readings.append(Reading(control=Control.HUMAN))
        reply = await chat.engine.handle_turn(message("Please connect me to a person."))
        assert reply.understanding is not None
        assert reply.understanding.rule == expected
        if expected == "control.voice_handoff":
            assert "Connecting you to a person." not in texts(reply.messages)
            team = choice(reply.messages, "GPU instances")
            reply = await chat.engine.handle_turn(message(button=team))
            assert [message.voice_transfer_to for message in reply.messages] == ["PLATFORM"]
        else:
            assert "Connecting you to a person." in texts(reply.messages)
            destinations = [m.voice_transfer_to for m in reply.messages if m.voice_transfer_to]
            assert destinations == (["FINANCE"] if handler == "transfer" else [])


@pytest.mark.parametrize(
    ("team", "destination"), [("FINANCE", "FINANCE"), ("PLATFORM", "PLATFORM"), (None, "PLATFORM")]
)
async def test_accepting_an_agent_offer_transfers_the_call(
    team: str | None,
    destination: str,
    tmp_path: Path,
    frozen_clock: FrozenClock,
    seeded_ids: IdGenerator,
) -> None:
    """Yes to an offer is an answer, not a request for a person: the workflow's own transfer
    step must put the destination on the reply."""
    graphs = tmp_path / "graphs"
    shutil.copytree(GRAPHS, graphs)
    transfer = graphs / "toy_voice_transfer"
    shutil.copytree(VOICE_GRAPHS / "toy_voice_transfer", transfer)
    given = "{}" if team is None else f"""{{team: "'{team}'"}}"""
    root = graphs / "toy_explain" / "graph.yaml"
    root.write_text(
        root.read_text()
        .replace("channels: [CLI]", "channels: [CLI, VOICE]")
        .replace('edges: {"yes": thanks, "no": thanks}', 'edges: {"yes": thanks, "no": transfer}')
        .replace(
            "  thanks:\n    type: RESPOND",
            "  transfer:\n"
            "    type: SUBGRAPH\n"
            "    graph: toy_voice_transfer@1\n"
            f"    input: {given}\n"
            "    edges: {TRANSFERRED: done, NOT_CHOSEN: done}\n\n"
            "  thanks:\n    type: RESPOND",
        )
    )

    async with chat_harness(frozen_clock, seeded_ids, graphs_dir=graphs) as chat:
        asked = await chat.engine.handle_turn(voice_message(button=intent_payload("TOY_EXPLAIN")))
        reply = await chat.engine.handle_turn(voice_message(button=choice(asked.messages, "No")))
        if team is None:
            assert all(message.voice_transfer_to is None for message in reply.messages)
            picked = choice(reply.messages, "GPU instances")
            reply = await chat.engine.handle_turn(voice_message(button=picked))

        assert [message.voice_transfer_to for message in reply.messages] == [destination]
        assert reply.messages[0].voice_transfer_turn_id == reply.turn_id
