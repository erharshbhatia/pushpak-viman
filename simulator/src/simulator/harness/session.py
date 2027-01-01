"""`open_harness`: the simulator's session — graphs loaded and the database migrated once;
a fresh world per scenario run."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

from engine.bootstrap import migrate_database
from simulator.harness.config import HarnessConfig
from simulator.harness.driver import HarnessDriver
from simulator.harness.engine import EngineWorldFactory
from simulator.harness.models import ModelUse
from simulator.harness.probe import HarnessProbe


@dataclass(frozen=True, slots=True, kw_only=True)
class Harness:
    driver: HarnessDriver
    probe: HarnessProbe
    model_configured: bool
    model_use: dict[str, ModelUse]
    """Scenario id → model use over all its runs."""


@asynccontextmanager
async def open_harness(config: HarnessConfig) -> AsyncIterator[Harness]:
    if config.database_url is not None:
        await asyncio.to_thread(migrate_database, config.database_url)
    factory = EngineWorldFactory(config)
    driver = HarnessDriver(factory)
    try:
        yield Harness(
            driver=driver,
            probe=HarnessProbe(lambda: driver.world),
            model_configured=factory.model_configured,
            model_use=factory.model_use,
        )
    finally:
        await driver.end_scenario()
