"""`/v1/chat` takes the local-only rule: it has no authentication and returns conversations."""

import httpx
import pytest
from fastapi import FastAPI

from engine.bootstrap import chat_policy
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.chat import create_chat_router
from engine.settings import BuilderSettings, Settings, WebSettings
from tests.conftest import make_settings

PAGE = "http://127.0.0.1:8080"
OTHER_PAGE = "http://localhost:3000"
PROXY = "10.1.0.10"
GATEWAY = "10.1.0.1"
READ = "/v1/chat/messages?user_key=5550100001"


class NoConversations:
    """Every request that passes the guard finds nothing: 404 on a read."""

    async def messages(self, **_: object) -> None:
        return None


def _app(**builder: object) -> FastAPI:
    settings: Settings = make_settings().model_copy(
        update={
            "builder": BuilderSettings.model_validate(builder),
            "web": WebSettings(static_dir=None, cors_origins=[OTHER_PAGE]),
        }
    )
    router = create_chat_router(NoConversations(), chat_policy(settings))  # type: ignore[arg-type]
    return create_api_app([router])


def _client(app: FastAPI, *, peer: str = "127.0.0.1", base: str = PAGE) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app, client=(peer, 40000))
    return httpx.AsyncClient(transport=transport, base_url=base)


async def _read(client: httpx.AsyncClient, **headers: str) -> tuple[int, str | None]:
    async with client:
        named = {name.replace("_", "-"): value for name, value in headers.items()}
        reply = await client.get(READ, headers=named)
    return reply.status_code, reply.json().get("code")


async def test_the_page_served_here_and_a_listed_origin_pass() -> None:
    assert (await _read(_client(_app()), sec_fetch_site="same-origin"))[0] == 404
    listed = await _read(_client(_app()), origin=OTHER_PAGE, sec_fetch_site="same-site")
    assert listed[0] == 404


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({"host": "attacker.example"}, "NOT_LOCAL"),
        ({"x_forwarded_for": "127.0.0.1"}, "NOT_LOCAL"),
        ({"x_builder_peer": "127.0.0.1"}, "NOT_LOCAL"),
        ({"origin": "https://attacker.example"}, "CROSS_SITE"),
        ({"origin": "null"}, "CROSS_SITE"),
        ({"sec_fetch_site": "cross-site"}, "CROSS_SITE"),
        ({"origin": "http://localhost:9999", "sec_fetch_site": "same-site"}, "CROSS_SITE"),
    ],
)
async def test_other_pages_cannot_read_a_conversation(headers: dict[str, str], code: str) -> None:
    assert await _read(_client(_app()), **headers) == (403, code)


async def test_other_machines_are_refused() -> None:
    assert await _read(_client(_app(), peer="10.1.2.3")) == (403, "NOT_LOCAL")
    assert await _read(_client(_app(), base="http://10.1.2.3:8080")) == (403, "NOT_LOCAL")


async def test_the_trusted_proxy_still_reaches_the_chat() -> None:
    app = _app(bind_host="10.1.0.20", trusted_proxy=PROXY, trusted_proxy_clients=[GATEWAY])
    through = {"host": "127.0.0.1:8088", "x_builder_peer": GATEWAY, "sec_fetch_site": "same-origin"}

    assert (await _read(_client(app, peer=PROXY), **through))[0] == 404
    assert await _read(_client(app, peer=PROXY), **{**through, "x_builder_peer": "10.9.9.9"}) == (
        403,
        "NOT_LOCAL",
    )


async def test_a_form_cannot_send_a_message() -> None:
    async with _client(_app()) as client:
        reply = await client.post(
            "/v1/chat/sessions",
            content='{"user_key": "5550100001"}',
            headers={"Content-Type": "text/plain"},
        )
    assert (reply.status_code, reply.json()["code"]) == (415, "UNSUPPORTED_MEDIA_TYPE")
