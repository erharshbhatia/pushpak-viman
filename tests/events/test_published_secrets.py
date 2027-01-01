"""A webhook secret published in this repository works on this machine only."""

import re
from collections.abc import Mapping
from typing import Any, cast

import httpx
import pytest
from pydantic import AnyHttpUrl, SecretStr
from ruamel.yaml import YAML

from connectors_gpucloud.connector import GpuCloudConnector, build_connector
from connectors_gpucloud.settings import GpuCloudSettings
from engine.bootstrap import (
    PublishedSecretInUse,
    create_engine_api,
    published_secrets,
    require_own_secrets,
)
from engine.entrypoints.api.app import create_api_app
from engine.entrypoints.api.webhooks import create_webhook_router
from engine.events.intake import EventIntake, EventRejected
from engine.settings import BuilderSettings, EventSettings, Settings
from mock_gpucloud.config import DEV_CALLBACK_SECRET
from tests.conftest import REPO_ROOT, make_settings

NAME = "RE_SECRET_INSTANCE_OPERATION"


def _settings(secret: str = DEV_CALLBACK_SECRET, **builder: object) -> Settings:
    return make_settings().model_copy(
        update={
            "events": EventSettings(secrets={NAME: SecretStr(secret)}),
            "builder": BuilderSettings.model_validate(builder),
        }
    )


def _calling(url: str) -> GpuCloudConnector:
    return build_connector(GpuCloudSettings(_env_file=None, base_url=AnyHttpUrl(url)))


def test_the_mocks_default_counts_as_published() -> None:
    assert published_secrets(_settings()) == [NAME]
    assert published_secrets(_settings("a-long-random-value")) == []


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "10.0.0.5", "engine.example.com"])
def test_a_wider_bind_host_is_refused(host: str) -> None:
    with pytest.raises(PublishedSecretInUse, match=NAME) as refused:
        require_own_secrets(_settings(bind_host=host))
    assert DEV_CALLBACK_SECRET not in str(refused.value)
    require_own_secrets(_settings("a-long-random-value", bind_host=host))


@pytest.mark.parametrize(
    "url", ["https://api.example.com", "http://10.0.0.7:8081", "http://93.184.216.34"]
)
def test_a_connector_that_calls_elsewhere_is_refused(url: str) -> None:
    with pytest.raises(PublishedSecretInUse, match="connector 'gpucloud' calls"):
        require_own_secrets(_settings(), [_calling(url)])


@pytest.mark.parametrize(
    "url", ["http://127.0.0.1:8081", "http://localhost:8081", "http://mock-gpucloud:8081"]
)
def test_this_machine_is_fine(url: str) -> None:
    require_own_secrets(_settings(), [_calling(url)])


def test_the_uvicorn_factory_refuses_before_building_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(NAME, DEV_CALLBACK_SECRET)
    monkeypatch.setenv("RE_BUILDER__ENABLED", "false")
    monkeypatch.setenv("RE_BUILDER__BIND_HOST", "0.0.0.0")
    with pytest.raises(PublishedSecretInUse):
        create_engine_api()


def _compose_value(text: str) -> str:
    """`${NAME:-default}` as compose fills it in with nothing set."""
    return re.sub(r"\$\{\w+:-([^}]*)\}", r"\1", text)


@pytest.mark.parametrize("service", ["engine-api", "worker"])
def test_the_compose_stack_still_starts(service: str) -> None:
    stack: Mapping[str, Any] = YAML(typ="safe").load((REPO_ROOT / "docker-compose.yml").read_text())
    env = {k: _compose_value(str(v)) for k, v in stack["services"][service]["environment"].items()}
    assert env[NAME] == DEV_CALLBACK_SECRET
    builder: dict[str, Any] = {
        "bind_host": env.get("RE_BUILDER__BIND_HOST", "127.0.0.1"),
        "trusted_proxy": env.get("RE_BUILDER__TRUSTED_PROXY"),
    }
    require_own_secrets(_settings(**builder), [_calling(env["GPUCLOUD_BASE_URL"])])


class UnsignedOnly:
    """An intake that finds every signature wrong: 401 shows that it was asked."""

    async def receive(self, *_: object) -> EventRejected:
        return EventRejected(reason="bad signature", status_code=401)


@pytest.mark.parametrize(
    ("local_hosts", "address", "status"),
    [
        ({"127.0.0.1"}, "127.0.0.1", 401),
        ({"10.1.0.20"}, "10.1.0.20", 401),
        ({"127.0.0.1"}, "10.1.0.20", 403),  # served wider than RE_BUILDER__BIND_HOST says
        (None, "10.1.0.20", 401),
    ],
)
async def test_events_signed_with_it_are_taken_only_here(
    local_hosts: set[str] | None, address: str, status: int
) -> None:
    router = create_webhook_router(cast(EventIntake, UnsignedOnly()), local_hosts=local_hosts)
    transport = httpx.ASGITransport(app=create_api_app([router]))
    async with httpx.AsyncClient(transport=transport, base_url=f"http://{address}") as client:
        reply = await client.post("/v1/webhooks/instance_operation", content=b"{}")
    assert reply.status_code == status
