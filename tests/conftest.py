"""Shared fixtures: Postgres testcontainer (migrated to head), frozen time, seeded ids, settings.

Tests marked `model` reach real Gemini; without GOOGLE_API_KEY they fail, never skip.
"""

import shutil
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import pytest
from alembic import command
from alembic.config import Config
from testcontainers.community.postgres import PostgresContainer

from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator, seeded_id_generator
from engine.observability.logging import reset_logging
from engine.settings import DatabaseSettings, LoggingSettings, Settings

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_GRAPHS = REPO_ROOT / "tests" / "fixtures" / "demo_graphs"
"""Workflows of the test tenant (`tests/reserve`): engine test data, never seeded or deployed."""
POSTGRES_IMAGE = "postgres:16-alpine"
FROZEN_AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
ID_SEED = 20260927

pytest_plugins = ["pytester", "tests.model_guard"]


def alembic_config(database_url: str) -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture(scope="session")
def postgres_url() -> Iterator[str]:
    """URL of a throwaway Postgres 16 with every migration applied (`upgrade head`)."""
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as container:
        url = container.get_connection_url()
        command.upgrade(alembic_config(url), "head")
        yield url


@pytest.fixture(autouse=True)
def _isolated_logging() -> Iterator[None]:
    """Each test starts and ends with structlog's defaults. Module loggers follow the current
    configuration, so one test's `configure_logging` onto its captured stderr must not
    outlive that stream."""
    yield
    reset_logging()


@pytest.fixture
def frozen_clock() -> FrozenClock:
    return FrozenClock(FROZEN_AT)


@pytest.fixture
def seeded_ids(frozen_clock: FrozenClock) -> UuidV7Generator:
    return seeded_id_generator(frozen_clock, seed=ID_SEED)


@pytest.fixture
def reserve_tenant(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Simulator worlds, extension hooks and event sources of the test tenant.

    The harness reads `config/` from the working directory, so the test runs in a copy of it
    whose event sources are the tenant's."""
    home = tmp_path_factory.mktemp("reserve")
    shutil.copytree(REPO_ROOT / "config", home / "config")
    shutil.copy(REPO_ROOT / "tests" / "reserve" / "event_sources.yaml", home / "config")
    monkeypatch.chdir(home)
    monkeypatch.setenv("SIM_PROVIDER", "tests.reserve.provider:provider")
    monkeypatch.setenv("RE_TOOLS__EXTENSION_HOOKS", '["tests.reserve.extension:install"]')


def make_settings(
    *, database_url: str | None = None, log_format: Literal["console", "json"] = "console"
) -> Settings:
    """Settings for tests: ignores the developer's .env; everything else explicit."""
    db = DatabaseSettings(url=database_url) if database_url else DatabaseSettings()
    return Settings(
        _env_file=None,
        db=db,
        logging=LoggingSettings(level="DEBUG", format=log_format),
    )
