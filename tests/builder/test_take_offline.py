"""Take a root graph offline: `GraphLifecycle.deactivate` removes the active pointer.

- routing stops offering the graph's intents after the next load;
- an open traversal keeps running on its pinned version;
- the change is audited (`DEACTIVATED`), idempotent, and refused with a reason for a
  subgraph or an unknown graph id;
- the graph can be activated again, and a version that is not active can then be retired.
"""

from pathlib import Path

from engine.application.builder.lifecycle import (
    Activated,
    Deactivated,
    GraphLifecycle,
    Retired,
)
from engine.application.builder.results import Missing, RefusalCode, Refused
from engine.bootstrap import Container, build_runtime
from engine.domain.graph_event import GraphEventKind
from engine.domain.traversal import TraversalStatus
from engine.domain.turn import Turn, TurnId
from engine.graph.compiled import GraphRef
from engine.graph.linter.context import ValidationEnv
from engine.routing.catalog import ActiveCatalog
from engine.runtime.port import Started, StartRequest
from tests.builder.conftest import ACTOR, import_dir, lifecycle, loader_for, open_case

SURVEY_1 = GraphRef("toy_survey", 1)


async def test_taking_a_graph_offline_stops_routing_and_audits_it(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    loader = loader_for(container)
    await loader.load()
    catalog = ActiveCatalog(loader.registry)
    assert catalog.current().get("toy_survey") is not None

    result = await lifecycle(container).deactivate("toy_survey", actor=ACTOR)
    await loader.load()

    assert result == Deactivated(graph_id="toy_survey", previous=1, changed=True, open_traversals=0)
    assert catalog.current().get("toy_survey") is None
    assert loader.registry.active("toy_survey") is None
    assert loader.registry.require(SURVEY_1).version == 1  # still resolvable
    async with container.uow_factory() as uow:
        page = await uow.graph_events.list_for(
            container.settings.runtime.tenant_id, "toy_survey", limit=10
        )
    newest = page.items[0]
    assert (newest.kind, newest.version, newest.actor) == (
        GraphEventKind.DEACTIVATED,
        1,
        ACTOR,
    )
    assert newest.details == {"open_traversals": 0}


async def test_an_open_traversal_keeps_running_on_its_pinned_version(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """Going offline only stops new starts."""
    await import_dir(container, toy_dir, env)
    loader = loader_for(container)
    await loader.load()
    runtime = build_runtime(container, loader.registry, owner="worker-a").runtime
    started = await runtime.start_traversal(
        StartRequest(graph="toy_survey@1", case_id=await open_case(container))
    )
    assert isinstance(started, Started)

    result = await lifecycle(container).deactivate("toy_survey", actor=ACTOR)
    assert isinstance(result, Deactivated)
    assert result.open_traversals == 1
    await loader.load()
    await runtime.deliver_turn(
        started.traversal_id, Turn(id=TurnId(container.ids.new()), text="Alice")
    )

    async with container.uow_factory() as uow:
        traversal = await uow.traversals.get(started.traversal_id)
    assert traversal is not None
    assert (traversal.graph_id, traversal.graph_version) == ("toy_survey", 1)
    assert traversal.status is TraversalStatus.AWAITING_INPUT
    assert traversal.frames[-1].cursor == "ask_likes"


async def test_offline_is_idempotent_and_reversible(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    service = lifecycle(container)

    first = await service.deactivate("toy_survey", actor=ACTOR)
    second = await service.deactivate("toy_survey", actor=ACTOR)
    retired = await service.retire(SURVEY_1, actor=ACTOR)

    assert isinstance(first, Deactivated)
    assert first.changed
    assert second == Deactivated(
        graph_id="toy_survey", previous=None, changed=False, open_traversals=0
    )
    # Offline, no version is active, so retiring the old active version is allowed.
    assert isinstance(retired, Retired)


async def test_offline_then_activate_again(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    service = lifecycle(container)
    await service.deactivate("toy_survey", actor=ACTOR)

    back = await service.activate(SURVEY_1, actor=ACTOR)

    assert back == Activated(ref="toy_survey@1", previous=None, changed=True)


async def test_refusals_are_explained(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    await import_dir(container, toy_dir, env)
    service = lifecycle(container)

    subgraph = await service.deactivate("toy_rating", actor=ACTOR)
    unknown = await service.deactivate("nothing_here", actor=ACTOR)

    assert isinstance(subgraph, Refused)
    assert subgraph.code is RefusalCode.NOT_ACTIVATABLE
    assert "subgraph" in subgraph.reason
    assert isinstance(unknown, Missing)
    assert "no stored version" in unknown.reason


async def test_a_special_graph_pinned_in_settings_goes_offline_with_a_note(
    container: Container, toy_dir: Path, env: ValidationEnv
) -> None:
    """The conversation layer starts the emergency and handoff graphs by their pinned ref,
    not through routing, so only their intent routing stops."""
    await import_dir(container, toy_dir, env)
    special = GraphLifecycle(
        uow_factory=container.uow_factory,
        clock=container.clock,
        ids=container.ids,
        notifier=container.graph_notifier,
        tenant_id=container.settings.runtime.tenant_id,
        pinned=(SURVEY_1,),
    )

    result = await special.deactivate("toy_survey", actor=ACTOR)

    assert isinstance(result, Deactivated)
    assert result.changed
    assert len(result.notes) == 1
    assert "still starts it by ref" in result.notes[0]
