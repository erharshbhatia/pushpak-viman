"""HTTP stage: auth headers, one re-authentication on 401, transport errors as values."""

from collections.abc import Mapping

import httpx

from engine.tools.errors import ToolError, ToolErrorCategory
from engine.tools.http import HttpReply, JsonHttpClient


class CountingAuth:
    def __init__(self) -> None:
        self.token = 1
        self.invalidated: list[Mapping[str, str]] = []

    async def headers(self) -> Mapping[str, str] | ToolError:
        return {"Authorization": f"Bearer t{self.token}"}

    async def invalidate(self, headers: Mapping[str, str]) -> None:
        self.invalidated.append(headers)
        self.token += 1


def client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=handler, base_url="http://provider.test")


async def test_401_invalidates_and_resends_once() -> None:
    seen: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["Authorization"])
        if request.headers["Authorization"] == "Bearer t1":
            return httpx.Response(401, json={"error": "expired"})
        return httpx.Response(200, json={"ok": True}, headers={"Retry-After": "3"})

    auth = CountingAuth()
    async with client(httpx.MockTransport(handle)) as http:
        reply = await JsonHttpClient(http, auth).post_json("/x", {"a": 1})
    assert isinstance(reply, HttpReply)
    assert reply.status_code == 200
    assert reply.body == {"ok": True}
    assert reply.retry_after_s() == 3.0
    assert seen == ["Bearer t1", "Bearer t2"]
    assert len(auth.invalidated) == 1


async def test_connect_error_is_transient_and_not_sent() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with client(httpx.MockTransport(handle)) as http:
        reply = await JsonHttpClient(http, CountingAuth()).post_json("/x", {})
    assert isinstance(reply, ToolError)
    assert reply.category is ToolErrorCategory.TRANSIENT
    assert reply.sent is False


async def test_read_timeout_may_have_been_sent() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    async with client(httpx.MockTransport(handle)) as http:
        reply = await JsonHttpClient(http, CountingAuth()).post_json("/x", {})
    assert isinstance(reply, ToolError)
    assert reply.sent is None


async def test_non_json_body_is_kept_as_text() -> None:
    async with client(httpx.MockTransport(lambda r: httpx.Response(502, text="gateway"))) as http:
        reply = await JsonHttpClient(http, CountingAuth()).post_json("/x", {})
    assert isinstance(reply, HttpReply)
    assert reply.body == "gateway"
