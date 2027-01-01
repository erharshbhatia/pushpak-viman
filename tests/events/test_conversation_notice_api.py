"""`POST /v1/notices/<name>`: a configured notice is signed, and queued once per id to its chat."""

import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from ruamel.yaml import YAML

from engine.bootstrap import build_engine_api
from engine.events.signature import sign
from tests.conftest import REPO_ROOT
from tests.runtime.conftest import HarnessFactory

SECRET = SecretStr("notice-secret")
URL = "/v1/notices/credit-added"
NOTICE = {
    "secret_env": "RE_SECRET_NOTICE",
    "id_field": "credit_id",
    "text": "Your credit was added.",
    "text_with_amount": "Your credit of {amount} was added.",
}


def messages_dir(target: Path) -> str:
    """The shipped messages with one notice configured."""
    yaml = YAML(typ="safe")
    texts = yaml.load(REPO_ROOT / "config/conversation/messages.en.yaml")
    yaml.dump({**texts, "notices": {"credit-added": NOTICE}}, target / "messages.en.yaml")
    return str(target)


async def test_a_notice_is_queued_once_for_its_chat(
    make_harness: HarnessFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async with make_harness() as harness:
        conversation_id = await harness.open_conversation(await harness.open_case())
        monkeypatch.setitem(harness.container.settings.events.secrets, "RE_SECRET_NOTICE", SECRET)
        settings = harness.container.settings
        conversation = settings.conversation.model_copy(
            update={"messages_dir": messages_dir(tmp_path)}
        )
        container = replace(
            harness.container, settings=settings.model_copy(update={"conversation": conversation})
        )
        transport = httpx.ASGITransport(app=build_engine_api(container, connectors=()))
        async with httpx.AsyncClient(transport=transport, base_url="http://engine") as client:

            async def post(chat: str, signature: str | None = None) -> httpx.Response:
                body = json.dumps(
                    {"credit_id": credit_id, "conversation_id": chat, "amount": "1234.50"}
                ).encode()
                header = signature or sign(SECRET, body)
                return await client.post(URL, content=body, headers={"X-Signature-256": header})

            credit_id = str(uuid4())
            assert (await post(str(conversation_id), "sha256=0")).status_code == 401
            assert (await post(str(uuid4()))).status_code == 404
            assert (await post(str(conversation_id))).status_code == 200
            assert (await post(str(conversation_id))).status_code == 200

        async with harness.container.uow_factory() as uow:
            turns = await uow.turns.recent(conversation_id, limit=5)
        assert len(turns) == 1
        message = turns[0].content["message"]
        assert isinstance(message, dict)
        assert message["text"] == "Your credit of ₹1,234.50 was added."
