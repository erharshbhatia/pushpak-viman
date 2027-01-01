"""Smoke test: container builds, a query runs, a structured log event
carries the bound trace IDs."""

import json

import pytest

from engine.bootstrap import build_container
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.observability.logging import get_logger
from engine.observability.trace_ids import trace_scope
from tests.conftest import make_settings


async def test_container_runs_a_query_and_logs_with_bound_ids(
    postgres_url: str,
    frozen_clock: FrozenClock,
    seeded_ids: UuidV7Generator,
    capsys: pytest.CaptureFixture[str],
) -> None:
    container = build_container(
        make_settings(database_url=postgres_url, log_format="json"),
        clock=frozen_clock,
        ids=seeded_ids,
    )
    conversation_id, traversal_id = container.ids.new(), container.ids.new()
    try:
        await container.db.ping()
        async with container.uow_factory() as uow:
            await uow.commit()
        with trace_scope(conversation_id=conversation_id, traversal_id=traversal_id, node_id="n1"):
            get_logger("smoke").info("smoke.query_ran", at=container.clock.now().isoformat())
    finally:
        await container.aclose()

    events = [json.loads(line) for line in capsys.readouterr().err.splitlines() if line]
    smoke = next(e for e in events if e["event"] == "smoke.query_ran")
    assert smoke["conversation_id"] == str(conversation_id)
    assert smoke["traversal_id"] == str(traversal_id)
    assert smoke["node_id"] == "n1"
    assert smoke["at"] == "2026-09-27T09:30:00+00:00"
