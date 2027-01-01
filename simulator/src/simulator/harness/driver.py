"""`SimulationDriver` over the in-process world.

Every action returns once the world has settled: the turn was handled, the webhook
correlated, due timers fired, and pending signals delivered (`World.settle`), so the next
`expect` sees a quiet world. A missing `GOOGLE_API_KEY` surfaces as a refused action (the
scenario needed a model), never as a silent pass.
"""

from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import assert_never

from engine.application.builder.ports import InlineFixture
from engine.models.port import ModelNotConfigured
from simulator.check_world import resolve_fixture
from simulator.driver import ActionFailed, ResolvedEvent
from simulator.harness.buttons import resolve_button
from simulator.harness.world import World, WorldFactory
from simulator.spec import (
    Attachment,
    ButtonPress,
    ContactSpec,
    FaultSpec,
    Scenario,
    TypedText,
    UserInput,
)

NO_MODEL_KEY = "a model call was needed but GOOGLE_API_KEY is not set (real Gemini only)"
START_INPUTS_UNSUPPORTED = (
    "`start_inputs:` gives a root graph values at start; this world cannot pass them (a "
    "standalone subgraph run or a preview)"
)
NO_STANDALONE = (
    "`input:` runs a subgraph standalone through the harness root, which only a builder "
    "scenario check builds; here the subgraph runs through its callers"
)


class HarnessDriver:
    """Builds a fresh world per scenario and acts on it.

    With `start_button` (a standalone subgraph world) every scenario starts by
    pressing it: the harness root's menu payload, which starts the subgraph (Layer 1)."""

    def __init__(
        self,
        factory: WorldFactory,
        *,
        start_button: str | None = None,
        fixtures: Mapping[str, InlineFixture] | None = None,
    ) -> None:
        self._factory = factory
        self._start_button = start_button
        self._fixtures = fixtures or {}
        self._world: World | None = None
        self.fixture_label: str | None = None

    @property
    def world(self) -> World:
        if self._world is None:
            raise RuntimeError("no scenario is running")
        return self._world

    async def start_scenario(self, scenario: Scenario) -> ActionFailed | None:
        self.fixture_label = None
        if scenario.input is not None and self._start_button is None:
            return ActionFailed(NO_STANDALONE)
        self._world = await self._factory.build(scenario.id)
        if scenario.start_inputs is not None:
            if self._start_button is not None or self.world.start_inputs is None:
                return ActionFailed(START_INPUTS_UNSUPPORTED)
            not_armed = self.world.start_inputs.arm(
                self.world.graph_under_test, scenario.start_inputs
            )
            if not_armed is not None:
                return ActionFailed(not_armed)
        fixture = resolve_fixture(scenario.fixture, self._fixtures)
        if isinstance(fixture, ActionFailed):
            return ActionFailed(fixture.reason, fixture_refused=True)
        refused = await self.world.mock.load_fixture(fixture)
        if refused is not None:
            return ActionFailed(refused.reason, fixture_refused=True)
        self.fixture_label = self.world.mock.fixture_label
        contact = scenario.contact
        if scenario.generated is not None and fixture is not None and contact.mobile is None:
            customers = await self.world.mock.customers()
            if customers:
                contact = contact.model_copy(update={"mobile": customers[0].user_key})
        await self.world.use_contact(contact)
        button = self._start_button
        if button is None:
            return None
        return await self._act(lambda: self.world.send(button=button))

    async def send_user(self, message: UserInput) -> ActionFailed | None:
        try:
            return await self._send_user(message)
        finally:
            if self.world.reader is not None:
                # Form matches and failed sends may never consume their scripted input.
                self.world.reader.clear_expected()

    async def _send_user(self, message: UserInput) -> ActionFailed | None:
        world = self.world
        match message:
            case str():
                return await self._act(lambda: world.send(text=message))
            case ButtonPress(button=button):
                payload = resolve_button(
                    button, shown=await world.shown_choices(), pending=await world.pending()
                )
                if isinstance(payload, ActionFailed):
                    return payload
                if world.reader is None:
                    return await self._act(lambda: world.send(button=payload))
                world.reader.pressing = True
                try:
                    return await self._act(lambda: world.send(button=payload))
                finally:
                    world.reader.pressing = False
            case Attachment(attachment=name):
                return ActionFailed(f"attachments are not supported yet ({name}; OCR is deferred)")
            case TypedText(text=text, model=model):
                if world.reader is None:
                    return ActionFailed("this world cannot take an expected model answer")
                reader = world.reader
                reader.expected = model
                return await self._act(lambda: world.send(text=text))
            case _:
                assert_never(message)

    async def switch_contact(self, contact: ContactSpec) -> ActionFailed | None:
        await self.world.use_contact(contact)
        return None

    async def post_event(self, event: ResolvedEvent) -> ActionFailed | None:
        return await self._act(lambda: self.world.mock.post_event(event))

    async def advance_clock(self, delta: timedelta) -> ActionFailed | None:
        # One clock: the mock's clock is the engine's FrozenClock plus its own offset.
        self.world.clock.advance(delta)
        return await self._act(_nothing)

    async def inject_fault(self, fault: FaultSpec) -> ActionFailed | None:
        if fault.node is not None:
            return self.world.visit_faults.arm(fault)
        return await self.world.mock.inject_fault(fault)

    async def end_scenario(self) -> None:
        if self._world is not None:
            world, self._world = self._world, None
            await world.aclose()

    async def _act(
        self, action: Callable[[], Awaitable[ActionFailed | None]]
    ) -> ActionFailed | None:
        try:
            refused = await action()
            await self.world.settle()
        except ModelNotConfigured:
            self.world.model_use.blocked = True
            return ActionFailed(NO_MODEL_KEY)
        return refused


async def _nothing() -> None:
    return None
