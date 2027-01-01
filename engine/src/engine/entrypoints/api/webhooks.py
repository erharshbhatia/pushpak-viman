"""`POST /v1/webhooks/{source}`: signed external events.

Responses: 200 after the event is committed (also for a duplicate), 401 bad signature
(nothing stored), 404 unknown source, 400 malformed body. The raw body is read unparsed so
the signature is checked over exactly the bytes the sender signed.

A source still on its published development secret can be signed for by anyone, so it answers
only on this machine (`local_hosts`); elsewhere it is 403.
"""

from collections.abc import Collection

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from engine.entrypoints.api.local_only import is_loopback_ip
from engine.events.intake import EventAccepted, EventIntake, EventRejected


def create_webhook_router(
    intake: EventIntake, *, local_hosts: Collection[str] | None = None
) -> APIRouter:
    """`local_hosts`, set while a published secret is in use: the only addresses, besides
    loopback, events may arrive on. None: no published secret, any address."""
    router = APIRouter()

    @router.post("/v1/webhooks/{source}")
    async def receive_event(source: str, request: Request) -> JSONResponse:
        server = request.scope.get("server")
        host = str(server[0]) if server else None
        if local_hosts is not None and not (is_loopback_ip(host) or host in local_hosts):
            return JSONResponse(
                {"error": "a published development secret is in use; set your own"},
                status_code=403,
            )
        body = await request.body()
        result = await intake.receive(source, body, dict(request.headers))
        match result:
            case EventRejected():
                return JSONResponse({"error": result.reason}, status_code=result.status_code)
            case EventAccepted():
                return JSONResponse(
                    {
                        "inbox_id": str(result.inbox_id),
                        "status": result.status.value,
                        "duplicate": result.duplicate,
                    }
                )

    return router
