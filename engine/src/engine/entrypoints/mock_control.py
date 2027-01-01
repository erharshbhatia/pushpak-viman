"""Dev tooling: load a mock backend scenario before a chat (`rengine chat --fixture`).

Talks to the mock's control API (`POST /_control/scenario {"ids": [...]}`) with the standard
library, so the engine keeps its HTTP client confined to the tool gateway (import contract
`vendor-httpx`)."""

import json
import urllib.error
import urllib.request

from engine.application.builder.ports import InlineFixture
from engine.domain.errors import EngineError

TIMEOUT_S = 5.0


class MockControlError(EngineError):
    """The mock's control API refused or could not be reached."""


def load_mock_scenario(base_url: str, scenario: str | InlineFixture) -> None:
    payload = (
        {"fixtures": [scenario.to_json()]}
        if isinstance(scenario, InlineFixture)
        else {"ids": [scenario]}
    )
    label = "inline fixture" if isinstance(scenario, InlineFixture) else repr(scenario)
    body = json.dumps(payload).encode()
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/_control/scenario",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:
            if reply.status >= 300:
                raise MockControlError(f"mock refused {label}: HTTP {reply.status}")
    except urllib.error.URLError as error:
        raise MockControlError(f"cannot load {label} at {base_url}: {error}") from error
