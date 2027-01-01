"""The simulator's preview world: described test customers, the failures the world
reports (and the builder explains), and the event key the conversation waits on."""

from pathlib import Path

from engine.application.builder.ports import WorldRefused
from engine.application.builder.preview_failures import FailureCode, explain
from simulator.preview import SimulatorPreviewWorlds
from simulator.preview_world import SimulatorPreviewWorld
from tests.simulator.preview.conftest import (
    HARNESS_GRAPHS,
    open_world,
    option_payload,
    texts,
    world_spec,
)

STOPS = Path(__file__).parent / "graphs"


async def test_every_fixture_is_a_described_test_customer(
    adapter: SimulatorPreviewWorlds,
) -> None:
    options = await adapter.options()

    assert len(options.fixtures) == 6
    for fixture in options.fixtures:
        assert fixture.summary, fixture.id
        assert fixture.tools, fixture.id
    by_id = {f.id: f for f in options.fixtures}
    assert "instances.get_health" in by_id["hardware_fault"].tools
    assert "REQUEST_QUOTA_INCREASE" in by_id["quota_reached"].intents
    assert all(c.summary for c in options.customers)


async def test_a_message_that_cannot_be_written_is_reported_with_its_node(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    world = await open_world(
        adapter,
        world_spec(STOPS, "preview_stops@1", start_intent="PREVIEW_STOPS", fixture=None),
        opened,
    )
    assert await world.failures() == ()

    feed = await world.start()

    assert not isinstance(feed, WorldRefused), feed
    [failed] = await world.failures()
    assert (failed.node_id, failed.node_type, failed.graph) == (
        "tell",
        "RESPOND",
        "preview_stops@1",
    )
    assert "could not be rendered" in failed.reason
    explained = explain(failed)
    assert explained.reason_code is FailureCode.MESSAGE_NOT_WRITTEN
    assert "it reads “status”, which has no value here" in explained.message


async def test_an_event_without_a_key_goes_to_what_the_conversation_waits_on(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    world = await open_world(
        adapter,
        world_spec(HARNESS_GRAPHS, "sim_restart@1", start_intent="SIM_RESTART", channel="cli"),
        opened,
    )
    feed = await world.start()
    assert not isinstance(feed, WorldRefused)
    assert await world.awaited_key("instance_operation") is None
    payload = option_payload(feed, "yes")
    feed = (await world.send(message_id="a", text=None, button=payload, after=None)).feed

    awaited = await world.awaited_key("instance_operation")

    assert awaited is not None
    assert awaited == await world._world.mock.latest_key("instance_operation")
    assert await world.awaited_key("another_source") is None
    done = await world.post_event(
        source="instance_operation", key=None, status="SUCCEEDED", after=feed.cursor
    )
    assert not isinstance(done, WorldRefused), done
    assert any("running again" in text for text in texts(done))
    assert await world.failures() == ()
