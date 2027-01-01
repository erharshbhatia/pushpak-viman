"""Signed callbacks to the engine: `POST {engine}/v1/webhooks/instance_operation` with
`X-Signature-256: sha256=<hex HMAC-SHA256(secret, raw body)>`."""

import asyncio
import hashlib
import hmac
from collections.abc import Awaitable, Callable
from typing import Final

import httpx
from pydantic import BaseModel, ConfigDict

from connectors_gpucloud.models import InstanceOperationEvent
from engine.observability.logging import get_logger

SIGNATURE_HEADER: Final = "X-Signature-256"
SOURCE: Final = "instance_operation"

log = get_logger(__name__)


class Delivery(BaseModel):
    """One attempt to deliver a callback."""

    model_config = ConfigDict(frozen=True)

    source: str
    event_id: str
    operation_id: str
    status_code: int | None
    error: str | None = None


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class CallbackSender:
    def __init__(
        self,
        *,
        engine_url: str,
        secret: str,
        timeout_s: float,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """A given `client` stays the caller's to close."""
        self._url = f"{engine_url.rstrip('/')}/v1/webhooks/{SOURCE}"
        self._secret = secret
        self._timeout_s = timeout_s
        self._client = client
        self._owned: httpx.AsyncClient | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self.deliveries: list[Delivery] = []

    async def send(self, event: InstanceOperationEvent) -> Delivery:
        body = event.model_dump_json().encode()
        headers = {
            "Content-Type": "application/json",
            SIGNATURE_HEADER: sign(self._secret, body),
        }
        status_code: int | None = None
        failure: str | None = None
        try:
            response = await self._http().post(self._url, content=body, headers=headers)
            status_code = response.status_code
        except httpx.HTTPError as error:
            failure = type(error).__name__
        delivery = Delivery(
            source=SOURCE,
            event_id=event.event_id,
            operation_id=event.operation_id,
            status_code=status_code,
            error=failure,
        )
        self.deliveries.append(delivery)
        log.info("mock.callback.sent", **delivery.model_dump())
        return delivery

    def later(self, delay_s: float, action: Callable[[], Awaitable[None]]) -> None:
        """Run `action` after `delay_s` seconds, in a task this sender owns."""

        async def run() -> None:
            await asyncio.sleep(delay_s)
            await action()

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def cancel_pending(self) -> None:
        for task in self._tasks:
            task.cancel()

    async def aclose(self) -> None:
        tasks = list(self._tasks)
        self.cancel_pending()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._owned is not None:
            await self._owned.aclose()

    def _http(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        if self._owned is None:
            self._owned = httpx.AsyncClient(timeout=self._timeout_s)
        return self._owned
