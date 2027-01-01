"""Harness configuration (one per `rengine sim run`)."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from simulator.provider import TenantProvider, configured_provider

START_AT = datetime(2026, 9, 27, 9, 30, tzinfo=UTC)
"""Every scenario starts at this instant (the mock fixtures' "today")."""
ID_SEED = 20260927


@dataclass(frozen=True, slots=True, kw_only=True)
class HarnessConfig:
    graph_under_test: str
    """Graph id whose latest traversal `assert: {outcome}` reads."""
    graphs_dir: Path | None = None
    """Every graph the scenarios need (roots, subgraphs, the emergency graph); imported per
    scenario unless the world factory is given another graph seed (a scenario check)."""
    database_url: str | None = None
    """A throwaway Postgres (wiped before every scenario); None = in-memory repositories."""
    extension_hooks: tuple[str, ...] = ()
    """More graph extension hooks (`package.module:function`) beside the tenant connector's,
    e.g. a test vocabulary of start inputs."""
    provider: TenantProvider = field(default_factory=configured_provider)
    """The business the worlds simulate (`SIM_PROVIDER` when not given)."""
    start_at: datetime = START_AT
    id_seed: int = ID_SEED

    def on(self, database_url: str) -> "HarnessConfig":
        return replace(self, database_url=database_url)
