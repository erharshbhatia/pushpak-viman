"""`SimulationDriver`: the write port the runner acts on the simulated world through.

P8a ships the port; P8b implements it with the in-process harness (engine container with a
`FrozenClock`, Postgres, the tenant's mock over ASGI, real Gemini). Each method returns only after
the engine has finished reacting (turn delivered, event correlated, timers swept), so the
next `expect` sees a settled world. A method returns `ActionFailed` when the world refused
the action (e.g. the webhook was rejected); exceptions mean a harness bug.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Protocol

from pydantic import JsonValue

from simulator.spec import ContactSpec, FaultSpec, Scenario, UserInput
from simulator.spec.script import EventMode


@dataclass(frozen=True, slots=True)
class ActionFailed:
    """The world refused an action; the scenario fails with this reason."""

    reason: str
    fixture_refused: bool = False


@dataclass(frozen=True, slots=True)
class ResolvedEvent:
    """An `event` entry with its `$` references replaced by values from the context."""

    source: str
    key: str
    status: str | None = None
    payload: dict[str, JsonValue] = field(default_factory=dict)
    mode: EventMode = "deliver"


class SimulationDriver(Protocol):
    """Acts for the customer and the outside world during one scenario."""

    async def start_scenario(self, scenario: Scenario) -> ActionFailed | None:
        """Reset the world (fresh engine state, mock state, clock), load `scenario.fixture`,
        and open the first conversation for `scenario.contact`."""
        ...

    async def send_user(self, message: UserInput) -> ActionFailed | None:
        """Deliver one customer message (text, button press, or attachment) on the current
        conversation and wait until the engine has replied."""
        ...

    async def switch_contact(self, contact: ContactSpec) -> ActionFailed | None:
        """Switch the customer to another conversation or channel (`new: true` opens a fresh
        conversation; `conversation` names one to return to later)."""
        ...

    async def post_event(self, event: ResolvedEvent) -> ActionFailed | None:
        """Deliver an external callback (signed like the real sender) and wait until it has
        been correlated and any resumed traversal has settled."""
        ...

    async def advance_clock(self, delta: timedelta) -> ActionFailed | None:
        """Move the shared test clock forward and fire every timer that fell due."""
        ...

    async def inject_fault(self, fault: FaultSpec) -> ActionFailed | None:
        """Make the next `fault.times` calls of `fault.tool` fail with `fault.kind`."""
        ...

    async def end_scenario(self) -> None:
        """Release the scenario's resources; called even when the scenario failed."""
        ...
