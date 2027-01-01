"""The simulator's preview worlds: one isolated world per preview, driven
turn by turn through the production conversation layer.

Every world here is driven by buttons (Layer 1), so no turn reaches a model and no
`GOOGLE_API_KEY` is needed.
"""

from dataclasses import replace
from datetime import timedelta

from connectors_gpucloud.client import HttpSupportApi
from connectors_gpucloud.connector import GpuCloudConnector
from engine.application.builder.ports import WorldRefused
from engine.application.builder.results import RefusalCode
from engine.application.visit_values import shown_mapping, visit_values
from engine.conversation.reading import Answer, AnswerKind, Reading
from engine.domain.traversal import TraversalStatus
from engine.domain.values import encode_value
from engine.settings import ToolSettings
from simulator.preview import CHANNELS, SimulatorPreviewWorlds, create
from simulator.preview_world import SimulatorPreviewWorld
from simulator.spec.script import ModelAnswer
from simulator.tenants.gpucloud import MOCK_URL
from tests.conftest import make_settings
from tests.simulator.preview.conftest import (
    CHECK_GRAPHS,
    HARNESS_GRAPHS,
    REPO_GRAPHS,
    TOY_GRAPHS,
    open_world,
    option_payload,
    texts,
    world_spec,
)


async def test_options_list_channels_fixtures_customers_and_events(
    adapter: SimulatorPreviewWorlds,
) -> None:
    options = await adapter.options()

    assert options.channels == CHANNELS
    assert "healthy" in {f.id for f in options.fixtures}
    assert any(c.fixture == "healthy" and c.user_key == "5550100001" for c in options.customers)
    sources = {s.name: s.statuses for s in options.event_sources}
    assert sources == {"instance_operation": ("SUCCEEDED", "FAILED")}
    assert {c.fixture for c in options.customers} == {f.id for f in options.fixtures}


async def test_a_world_holds_only_the_mock_and_the_builtin_connectors(
    opened: list[SimulatorPreviewWorld],
) -> None:
    """Even when the engine configures live connector factories, a world's
    gateway holds the mock-backed tenant connector and the built-in one, nothing else."""
    settings = make_settings().model_copy(
        update={"tools": ToolSettings(connectors=["connectors_gpucloud.connector:from_settings"])}
    )
    adapter = create(settings)
    world = await open_world(adapter, world_spec(REPO_GRAPHS, "usage_and_cost@1"), opened)

    engine = world._engine
    packages = sorted(connector.package for connector in engine.tools.connectors)
    gpucloud = next(c for c in engine.tools.connectors if c.package == "gpucloud")

    assert packages == ["engine", "gpucloud"]
    assert isinstance(gpucloud, GpuCloudConnector)
    assert isinstance(gpucloud._api, HttpSupportApi)
    assert str(gpucloud._api._client.base_url).startswith(MOCK_URL)


async def test_start_presses_the_menu_choice_and_buttons_finish_the_graph(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    world = await open_world(
        adapter,
        world_spec(CHECK_GRAPHS, "sim_rate@1", start_intent="SIM_RATE", channel="cli"),
        opened,
    )

    started = await world.start()
    assert not isinstance(started, WorldRefused)
    assert any("Are you happy" in text for text in texts(started))

    sent = await world.send(
        message_id="m1", text=None, button=option_payload(started, "yes"), after=started.cursor
    )

    assert any("Thank you" in text for text in texts(sent.feed))
    assert sent.feed.entries[0].direction.value == "IN"
    assert world.model_calls == 0
    assert world.user_key == "5550100001"
    async with world._world.uow_factory() as uow:
        pending = await uow.outbox.claim_pending(channel="cli", now=world.clock_at, limit=10)
    assert pending == []  # settling delivers the outbox


async def test_a_repeated_message_id_is_a_duplicate(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    world = await open_world(
        adapter,
        world_spec(CHECK_GRAPHS, "sim_rate@1", start_intent="SIM_RATE", channel="cli"),
        opened,
    )
    started = await world.start()
    assert not isinstance(started, WorldRefused)
    button = option_payload(started, "yes")

    first = await world.send(message_id="m1", text=None, button=button, after=None)
    again = await world.send(message_id="m1", text=None, button=button, after=None)

    assert (first.duplicate, again.duplicate) == (False, True)
    assert texts(first.feed) == texts(again.feed)


async def test_advance_fires_a_due_timer(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    """`toy_survey` waits 10 s (`WAIT_TIMER`) before thanking; nothing moves the frozen clock
    but `advance`."""
    world = await open_world(
        adapter,
        world_spec(TOY_GRAPHS, "toy_survey@1", start_intent="toy_survey", fixture=None),
        opened,
    )
    feed = await world.start()
    assert not isinstance(feed, WorldRefused)
    # A typed answer is read by the model; the test gives the reading.
    reader = world._world.reader
    assert reader is not None
    reader.expected = ModelAnswer(
        reading=Reading(
            answer=Answer(kind=AnswerKind.VALUE, value="Alice", whole_message=True, confidence=1)
        )
    )
    feed = (await world.send(message_id="n", text="Alice", button=None, after=None)).feed
    feed = (
        await world.send(message_id="l", text=None, button=option_payload(feed, "yes"), after=None)
    ).feed
    feed = (
        await world.send(message_id="r", text=None, button=option_payload(feed, "5"), after=None)
    ).feed
    assert not any("All done" in text for text in texts(feed))
    before = world.clock_at

    advanced = await world.advance(timedelta(seconds=10), after=feed.cursor)

    assert world.clock_at == before + timedelta(seconds=10)
    assert any("Thanks, Alice. All done." in text for text in texts(advanced))
    assert world.model_calls == 0


async def test_a_mock_restart_callback_resumes_the_waiting_traversal(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    """The mock signs and posts the restart callback to the world's webhook
    router, the wait resumes, and the reply comes from the confirmed outcome."""
    world = await open_world(
        adapter,
        world_spec(HARNESS_GRAPHS, "sim_restart@1", start_intent="SIM_RESTART", channel="cli"),
        opened,
    )
    feed = await world.start()
    assert not isinstance(feed, WorldRefused)
    payload = option_payload(feed, "yes")
    feed = (await world.send(message_id="a", text=None, button=payload, after=None)).feed
    assert not any("running again" in text for text in texts(feed))

    done = await world.post_event(
        source="instance_operation", key=None, status="SUCCEEDED", after=feed.cursor
    )

    assert not isinstance(done, WorldRefused), done
    assert any("running again" in text for text in texts(done))
    [traversal] = world._world.tracker.touched
    report = await world.traversal_report(traversal)
    assert report is not None
    assert report.traversal.graph_id == "sim_restart"
    assert report.traversal.status is TraversalStatus.COMPLETED
    assert {"instances.restart"} <= {call.operation for call in report.tool_calls}

    # The input rebuilt from the visit log is the ctx the engine really holds.
    last = report.visits[-1]
    held = {
        slot: encode_value(fact.value) for slot, fact in report.traversal.frames[-1].ctx.items()
    }
    assert held
    values = visit_values(report.visits, report.traversal)
    assert values[last.visit_seq].input == shown_mapping(held)
    by_seq = {call.visit_seq for call in report.tool_calls}
    assert by_seq <= {visit.visit_seq for visit in report.visits}


async def test_a_refused_event_is_a_refusal_not_an_error(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    world = await open_world(adapter, world_spec(CHECK_GRAPHS, "sim_rate@1"), opened)
    await world.start()

    no_operation = await world.post_event(
        source="instance_operation", key=None, status="SUCCEEDED", after=None
    )
    unknown = await world.post_event(source="nope", key="X", status="PAID", after=None)

    assert isinstance(no_operation, WorldRefused)
    assert no_operation.code is RefusalCode.REFUSED
    assert isinstance(unknown, WorldRefused)
    assert "unknown event source" in unknown.reason


async def test_an_unknown_start_intent_is_not_previewable(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    world = await open_world(
        adapter,
        world_spec(CHECK_GRAPHS, "sim_rate@1", start_intent="NO_SUCH", channel="cli"),
        opened,
    )

    refused = await world.start()

    assert isinstance(refused, WorldRefused)
    assert refused.code is RefusalCode.NOT_PREVIEWABLE


async def test_a_world_whose_graphs_do_not_compile_is_refused(
    adapter: SimulatorPreviewWorlds,
) -> None:
    spec = world_spec(CHECK_GRAPHS, "sim_rate@1")
    rate = next(row for row in spec.rows if row.graph_id == "sim_rate")
    broken = {**rate.spec, "nodes": "not nodes"}
    rows = tuple(row if row is not rate else replace(rate, spec=broken) for row in spec.rows)

    refused = await adapter.open(world_spec(CHECK_GRAPHS, "sim_rate@1", rows=rows))

    assert isinstance(refused, WorldRefused)
    assert refused.code is RefusalCode.NOT_PREVIEWABLE
    assert "sim_rate@1" in refused.reason


async def test_an_unknown_fixture_or_channel_is_refused(adapter: SimulatorPreviewWorlds) -> None:
    fixture = await adapter.open(world_spec(CHECK_GRAPHS, "sim_rate@1", fixture="no_such"))
    channel = await adapter.open(world_spec(CHECK_GRAPHS, "sim_rate@1", channel="fax"))

    assert isinstance(fixture, WorldRefused)
    assert fixture.code is RefusalCode.REFUSED
    assert isinstance(channel, WorldRefused)
    assert channel.code is RefusalCode.REFUSED


async def test_a_world_runs_under_its_own_tenant(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    """Tenant `preview`, never the live tenant."""
    world = await open_world(adapter, world_spec(CHECK_GRAPHS, "sim_rate@1"), opened)

    async with world._world.uow_factory() as uow:
        stored = await uow.graphs.get("preview", "sim_rate", 1)
        live = await uow.graphs.get("default", "sim_rate", 1)

    assert stored is not None
    assert live is None


async def test_an_unrelated_broken_graph_does_not_block_the_target(
    adapter: SimulatorPreviewWorlds, opened: list[SimulatorPreviewWorld]
) -> None:
    """Only the target, the world's active roots and what they call must load."""
    spec = world_spec(CHECK_GRAPHS, "sim_rate@1")
    stars = next(row for row in spec.rows if row.graph_id == "sim_stars")
    orphan = replace(stars, graph_id="sim_orphan", spec={**stars.spec, "nodes": "broken"})

    world = await adapter.open(replace(spec, rows=(*spec.rows, orphan)))

    assert isinstance(world, SimulatorPreviewWorld)
    opened.append(world)


async def test_aclose_releases_the_world(adapter: SimulatorPreviewWorlds) -> None:
    world = await adapter.open(world_spec(CHECK_GRAPHS, "sim_rate@1"))
    assert isinstance(world, SimulatorPreviewWorld)
    await world.start()

    await world.aclose()

    assert world._world.closers == []
