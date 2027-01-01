"""Signed HTTP endpoints for configured conversation notices."""

from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field, SecretStr, ValidationError, create_model

from engine.conversation.messages import NoticeDefinition
from engine.conversation.notices import ConversationNotice, ConversationNotices
from engine.events.signature import is_valid_signature


def create_conversation_notice_router(
    notices: ConversationNotices,
    *,
    name: str,
    definition: NoticeDefinition,
    secret: SecretStr | None,
) -> APIRouter:
    router = APIRouter()
    payload_model = create_model(
        "ConversationNoticePayload",
        __base__=ConversationNotice,
        notice_id=(UUID, Field(validation_alias=definition.id_field)),
    )

    @router.post(f"/v1/notices/{name}")
    async def receive_notice(request: Request) -> JSONResponse:
        body = await request.body()
        if not is_valid_signature(secret, body, request.headers.get("X-Signature-256")):
            return JSONResponse({"error": "invalid signature"}, status_code=401)
        try:
            notice = payload_model.model_validate_json(body)
        except ValidationError:
            return JSONResponse({"error": "invalid body"}, status_code=400)
        queued = await notices.announce(name=name, definition=definition, notice=notice)
        if not queued:
            return JSONResponse({"error": "unknown conversation"}, status_code=404)
        return JSONResponse({"queued": True})

    return router
