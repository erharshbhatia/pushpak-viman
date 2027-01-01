"""A preview through `engine-api` with real Gemini (`make test-model`).

The author chats with the open `renew_reservation` draft without activating it: free text goes
through the world's reading model and reaches the draft copy (`renew_reservation@draft:1`,
installed as `renew_reservation@2`), while the live active version stays `renew_reservation@1`.
"""

import httpx
import pytest

from engine.bootstrap import build_engine_api
from engine.domain.clock import FrozenClock
from engine.domain.ids import UuidV7Generator
from engine.settings import Settings
from simulator.preview import SimulatorPreviewWorlds
from tests.builder.api.conftest import BASE, CLIENT_HEADERS, PREFIX
from tests.builder.checks.conftest import ScriptedChecker
from tests.builder.previews.conftest import live_store

pytestmark = pytest.mark.model


async def test_free_text_reaches_the_draft_in_its_preview_world(
    frozen_clock: FrozenClock, seeded_ids: UuidV7Generator, reserve_tenant: None
) -> None:
    models = Settings().models
    live = await live_store(frozen_clock, seeded_ids, models)
    app = build_engine_api(
        live, checker=ScriptedChecker(), preview_worlds=SimulatorPreviewWorlds(models=models)
    )
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url=BASE, headers=CLIENT_HEADERS
            ) as client,
        ):
            await client.post(
                f"{PREFIX}/drafts",
                json={"graph_id": "renew_reservation", "kind": "ROOT", "from_version": 1},
            )
            created = await client.post(
                f"{PREFIX}/previews",
                json={
                    "target": {"kind": "draft", "graph_id": "renew_reservation", "revision": 1},
                    "fixture": "one_account_one_due",
                },
            )
            assert created.status_code == 201, created.text
            preview = f"{PREFIX}/previews/{created.json()['preview_id']}"

            turn = await client.post(
                f"{preview}/turns",
                json={"message_id": "t1", "text": "I want to renew my GPU reservation"},
            )
            session = (await client.get(preview)).json()
            graphs = (await client.get(f"{PREFIX}/graphs")).json()
    finally:
        await live.aclose()

    assert turn.status_code == 200, turn.text
    replies = [m for m in turn.json()["messages"] if m["meta"] and m["meta"]["source"] == "turn"]
    assert replies, turn.json()
    meta = replies[0]["meta"]
    assert (meta["act"], meta["target_graph"]) == ("Start", "renew_reservation"), meta
    assert meta["target_ref"] == "renew_reservation@draft:1"
    assert session["model_calls"] > 0
    [renew_reservation] = [g for g in graphs if g["graph_id"] == "renew_reservation"]
    assert renew_reservation["active"] == 1
