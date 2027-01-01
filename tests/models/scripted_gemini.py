"""A scripted Gemini behind the real SDKs: google-genai and ADK run unchanged, only the HTTP
transport is ours. Each request gets the next scripted reply; nothing reaches the network.

It proves what our adapter does with a model's replies (budgets, evidence, corrections). How a
model behaves is for the live conformance suite.
"""

import json
from collections.abc import Callable, Mapping
from typing import Any

import httpx
import pytest
from google import genai
from google.genai import types
from pydantic import SecretStr

from engine.models import adk_agent_runner, genai_client

type Json = dict[str, Any]
type Reply = Json | Callable[["ScriptedGemini"], Json]


class ScriptedGemini:
    def __init__(self, *replies: Reply) -> None:
        self._replies = list(replies)
        self.requests: list[Json] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        assert self._replies, "the engine asked the model more often than the script allows"
        reply = self._replies.pop(0)
        return httpx.Response(200, json=reply if isinstance(reply, dict) else reply(self))

    @property
    def unused_replies(self) -> int:
        return len(self._replies)

    def tool_results(self) -> list[Json]:
        """Every tool result in the latest request, in order."""
        return [
            part["functionResponse"]["response"]
            for content in self.requests[-1]["contents"]
            for part in content["parts"]
            if "functionResponse" in part
        ]

    def evidence_refs(self) -> list[str]:
        """The refs the model was given to cite; a failed call has none."""
        return [r["evidence_ref"] for r in self.tool_results() if "evidence_ref" in r]

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Every Gemini client the engine opens from now on talks to this script."""

        def client(api_key: SecretStr) -> genai.Client:
            http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
            return genai.Client(
                api_key=api_key.get_secret_value(),
                http_options=types.HttpOptions(httpx_async_client=http),
            )

        monkeypatch.setattr(genai_client, "new_gemini_client", client)
        monkeypatch.setattr(adk_agent_runner, "new_gemini_client", client)


def _reply(parts: list[Json], tokens: int) -> Json:
    return {
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}],
        "usageMetadata": {
            "promptTokenCount": tokens - 3,
            "candidatesTokenCount": 2,
            "thoughtsTokenCount": 1,
            "totalTokenCount": tokens,
        },
        "modelVersion": "gemini-scripted",
    }


def calls(*requested: tuple[str, Mapping[str, object]], tokens: int = 100) -> Json:
    """The model asks for these tools in one turn."""
    parts = [{"functionCall": {"name": name, "args": dict(args)}} for name, args in requested]
    return _reply(parts, tokens)


def submit(result: Mapping[str, object], tokens: int = 100) -> Json:
    return calls(("submit_result", result), tokens=tokens)


def says(text: str, tokens: int = 100) -> Json:
    return _reply([{"text": text}], tokens)
