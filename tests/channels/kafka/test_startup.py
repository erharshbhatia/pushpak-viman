"""Kafka startup configuration and composition, without opening network connections."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import SecretStr, ValidationError

from engine import bootstrap
from engine.settings import EventSettings, KafkaSettings, ToolSettings
from engine.tools.sdk import Connector, ConnectorDescription
from tests.conftest import make_settings


@pytest.mark.parametrize("target", ["uat", "prod"])
async def test_nonlocal_refuses_missing_dead_letter(
    monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    settings = make_settings().model_copy(
        update={
            "kafka": KafkaSettings(enabled=True),
            "tools": ToolSettings.model_validate({"target": target}),
        }
    )
    monkeypatch.setattr(bootstrap, "Settings", lambda: settings)
    build = Mock()
    monkeypatch.setattr(bootstrap, "build_container", build)
    with pytest.raises(SystemExit, match="DEAD_LETTER_TOPIC is required outside local"):
        await bootstrap.run_kafka_channel()
    build.assert_not_called()


async def test_disabled_refuses_before_build(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bootstrap, "Settings", make_settings)
    with pytest.raises(SystemExit, match="RE_KAFKA__ENABLED=true"):
        await bootstrap.run_kafka_channel()


@pytest.mark.parametrize(("target", "dead_letter"), [("local", None), ("prod", "turn.dead")])
async def test_startup_wires_intake_delivery_and_cleanup(
    monkeypatch: pytest.MonkeyPatch, target: str, dead_letter: str | None
) -> None:
    kafka = KafkaSettings(
        enabled=True,
        channel_map={"WEB": "webchat", "VOICE": "voice"},
        dead_letter_topic=dead_letter,
        fetch_max_records=23,
    )
    settings = make_settings().model_copy(
        update={
            "kafka": kafka,
            "tools": ToolSettings.model_validate({"target": target}),
        }
    )
    monkeypatch.setattr(bootstrap, "Settings", lambda: settings)
    container = bootstrap.build_container(settings, persistence="memory", configure_logs=False)
    monkeypatch.setattr(bootstrap, "build_container", lambda _: container)
    producer = Mock()
    engine = SimpleNamespace(
        kafka_producer=producer,
        handle_turn=AsyncMock(),
        aclose=AsyncMock(),
        tools=bootstrap.build_tools(container, connectors=[]),
    )
    monkeypatch.setattr(bootstrap, "build_conversation_engine", Mock(return_value=engine))
    loader = Mock()
    monkeypatch.setattr(bootstrap, "build_graph_loader", Mock(return_value=loader))

    @asynccontextmanager
    async def loaded(*args: object, **kwargs: object) -> AsyncIterator[None]:
        yield

    monkeypatch.setattr(bootstrap, "keep_graphs_loaded", loaded)
    keep_guardrails = Mock(side_effect=loaded)
    monkeypatch.setattr(bootstrap, "keep_guardrails_fresh", keep_guardrails)
    consumer = Mock()
    create_consumer = Mock(return_value=consumer)
    monkeypatch.setattr(bootstrap, "create_kafka_consumer", create_consumer)
    instance = SimpleNamespace(run=AsyncMock())
    intake = Mock(return_value=instance)
    monkeypatch.setattr(bootstrap, "KafkaIntake", intake)
    delivery = SimpleNamespace(deliver_pending=AsyncMock())
    build_delivery = Mock(return_value=delivery)
    monkeypatch.setattr(bootstrap, "build_outbox_delivery", build_delivery)
    await bootstrap.run_kafka_channel()
    create_consumer.assert_called_once_with(kafka)
    keep_guardrails.assert_called_once_with(settings.conversation, engine)
    kwargs = intake.call_args.kwargs
    assert kwargs["consumer"] is consumer
    assert kwargs["handle"] is engine.handle_turn
    assert kwargs["dead_letter"] is producer
    assert kwargs["dead_letter_topic"] == dead_letter
    assert kwargs["channel_map"] == kafka.channel_map
    assert [call.args[1].name for call in build_delivery.call_args_list] == ["voice", "webchat"]
    await kwargs["after_turn"]()
    assert delivery.deliver_pending.await_count == 2
    instance.run.assert_awaited_once()
    engine.aclose.assert_awaited_once()


@pytest.mark.parametrize("process", ["run_kafka_channel", "run_engine_worker"])
async def test_a_process_that_calls_a_real_api_refuses_a_published_secret(
    monkeypatch: pytest.MonkeyPatch, process: str
) -> None:
    settings = make_settings().model_copy(
        update={
            "kafka": KafkaSettings(enabled=True),
            "events": EventSettings(secrets={"RE_SECRET_ORDERS": SecretStr("dev-orders-secret")}),
        }
    )
    monkeypatch.setattr(bootstrap, "Settings", lambda: settings)
    container = bootstrap.build_container(settings, persistence="memory", configure_logs=False)
    monkeypatch.setattr(bootstrap, "build_container", lambda _: container)

    class Remote(Connector):
        package = "remote"

        def connection_description(self) -> ConnectorDescription:
            return ConnectorDescription(title="Remote", endpoint="https://api.example.com")

    engine = SimpleNamespace(tools=bootstrap.build_tools(container, connectors=[Remote()]))
    monkeypatch.setattr(bootstrap, "build_conversation_engine", Mock(return_value=engine))
    monkeypatch.setattr(bootstrap, "build_graph_loader", Mock())
    started = Mock()
    monkeypatch.setattr(bootstrap, "keep_graphs_loaded", started)

    with pytest.raises(bootstrap.PublishedSecretInUse, match=r"'remote' calls 'api\.example\.com'"):
        await getattr(bootstrap, process)()
    started.assert_not_called()


def test_channel_keys_and_batch_size_are_validated() -> None:
    with pytest.raises(ValidationError):
        KafkaSettings(channel_map={"SMS": "sms"})
    with pytest.raises(ValidationError):
        KafkaSettings(fetch_max_records=0)
    assert KafkaSettings(channel_map={}).channel_map == {}
