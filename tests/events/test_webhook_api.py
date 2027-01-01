"""`POST /v1/webhooks/{source}` over ASGI: 401 on a bad signature with nothing stored,
200 after commit (duplicates too), and the route P8b and the mock post to."""

import httpx

from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.webhooks import create_webhook_router
from tests.events.support import AUTHORITATIVE, GRAPHS, callback_body, event_env, signed
from tests.runtime.conftest import HarnessFactory


async def test_webhook_endpoint_verifies_and_acknowledges(make_harness: HarnessFactory) -> None:
    async with make_harness(graphs_dir=GRAPHS) as harness:
        env = event_env(harness)
        app = create_api_app([create_webhook_router(env.intake)])
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://engine") as client:
            body = callback_body()
            url = f"/v1/webhooks/{AUTHORITATIVE}"
            forged = await client.post(url, content=body, headers={"X-Signature-256": "sha256=0"})
            assert forged.status_code == 401
            async with harness.container.uow_factory() as uow:
                assert (
                    await uow.event_inbox.list_unmatched_by_key(
                        "default", source=AUTHORITATIVE, correlation_key="ref-1", limit=5
                    )
                    == []
                )
            accepted = await client.post(url, content=body, headers=signed(body))
            assert accepted.status_code == 200
            assert accepted.json()["status"] == "UNMATCHED"
            assert accepted.json()["duplicate"] is False
            again = await client.post(url, content=body, headers=signed(body))
            assert again.status_code == 200
            assert again.json()["duplicate"] is True
            unknown = await client.post("/v1/webhooks/nobody", content=body, headers=signed(body))
            assert unknown.status_code == 404
            health = await client.get("/healthz")
            assert health.json() == {"status": "ok"}
