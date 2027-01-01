"""HTTP stage of the gateway pipeline: an httpx adapter connectors use to reach providers.

`JsonHttpClient.post_json(path, body)` authenticates the request through an `AuthProvider`
(re-authenticating once on 401), sends it, and returns the reply or a `ToolError` for
transport failures. Status and body interpretation (including a 2xx failure body, X-2) is
the caller's: the connector's envelope mapper knows the provider's body shape, and
`errors.http_status_category` covers statuses the body doesn't explain. The per-operation
timeout is enforced by the gateway around the whole operation.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field

import httpx

from engine.tools.auth import AuthProvider
from engine.tools.errors import ToolError, ToolErrorCategory


@dataclass(frozen=True, slots=True)
class HttpReply:
    status_code: int
    body: object
    """Decoded JSON; `None` for an empty body."""
    headers: Mapping[str, str] = field(default_factory=dict)

    def retry_after_s(self) -> float | None:
        value = self.headers.get("retry-after")
        try:
            return float(value) if value is not None else None
        except ValueError:
            return None


class JsonHttpClient:
    """POST-JSON client over one base URL with an auth provider."""

    def __init__(self, client: httpx.AsyncClient, auth: AuthProvider) -> None:
        self._client = client
        self._auth = auth

    async def post_json(
        self, path: str, body: object, *, authenticated: bool = True
    ) -> HttpReply | ToolError:
        reply = await self._send(path, body, authenticated)
        if isinstance(reply, HttpReply) and reply.status_code == 401 and authenticated:
            # The token may have been revoked or expired early: refresh once and resend
            # (a 401 means the provider did not act, so resending is safe for writes too).
            reply = await self._send(path, body, authenticated, retrying=True)
        return reply

    async def _send(
        self, path: str, body: object, authenticated: bool, *, retrying: bool = False
    ) -> HttpReply | ToolError:
        headers: Mapping[str, str] = {}
        if authenticated:
            got = await self._auth.headers()
            if isinstance(got, ToolError):
                return got
            headers = got
        try:
            response = await self._client.post(path, json=body, headers=dict(headers))
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            return ToolError(ToolErrorCategory.TRANSIENT, message=repr(error), sent=False)
        except httpx.TimeoutException as error:
            return ToolError(ToolErrorCategory.TRANSIENT, message=repr(error), sent=None)
        except httpx.TransportError as error:
            return ToolError(ToolErrorCategory.TRANSIENT, message=repr(error), sent=None)
        if response.status_code == 401 and authenticated and not retrying:
            await self._auth.invalidate(headers)
        return HttpReply(
            status_code=response.status_code,
            body=_decode(response),
            headers={k.lower(): v for k, v in response.headers.items()},
        )


def _decode(response: httpx.Response) -> object:
    if not response.content:
        return None
    try:
        return response.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return response.text
