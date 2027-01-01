"""Event source config and signatures (HMAC shared secret)."""

import hashlib
import hmac
from pathlib import Path

import pytest
from pydantic import SecretStr

from engine.domain.inbox import EventKind
from engine.events.signature import is_valid_signature, sign
from engine.events.sources import (
    EventSourceConfigError,
    InvalidBody,
    NormalizedEvent,
    load_event_sources,
)

REPO = Path(__file__).resolve().parents[2]


def test_signature_is_hmac_sha256_hex_over_the_raw_body() -> None:
    secret = SecretStr("s3cret")
    body = b'{"a": 1}'
    header = sign(secret, body)
    assert header == "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert is_valid_signature(secret, body, header)
    assert not is_valid_signature(secret, body + b" ", header)
    assert not is_valid_signature(SecretStr("other"), body, header)
    assert not is_valid_signature(None, body, header)
    assert not is_valid_signature(secret, body, header[7:])


def test_signature_matches_the_mock_webhook_signer() -> None:
    from mock_gpucloud.webhooks import sign as mock_sign

    body = b'{"event_id": "op-000001"}'
    assert mock_sign("dev-secret", body) == sign(SecretStr("dev-secret"), body)


def test_repository_config_loads_its_source_with_its_model() -> None:
    secrets = {"RE_SECRET_INSTANCE_OPERATION": SecretStr("p")}
    source = load_event_sources(REPO / "config" / "event_sources.yaml", secrets).get(
        "instance_operation"
    )
    assert source is not None
    assert source.kind is EventKind.AUTHORITATIVE
    assert source.secret == secrets["RE_SECRET_INSTANCE_OPERATION"]
    body = (
        b'{"event_id": "op-000001:SUCCEEDED", "operation_id": "op-000001",'
        b' "instance_id": "gpu-inst-0001", "status": "SUCCEEDED",'
        b' "occurred_at": "2026-10-04T10:00:00Z"}'
    )
    normalized = source.normalize(body)
    assert isinstance(normalized, NormalizedEvent)
    assert (normalized.event_id, normalized.correlation_key) == (
        "op-000001:SUCCEEDED",
        "op-000001",
    )
    assert normalized.payload["status"] == "SUCCEEDED"
    assert "detail" not in normalized.payload  # None fields read as UNKNOWN in graphs
    assert isinstance(source.normalize(b"not json"), InvalidBody)
    assert isinstance(source.normalize(b'{"event_id": "x"}'), InvalidBody)
    assert isinstance(source.normalize(body.replace(b"SUCCEEDED", b"DONE")), InvalidBody)


def test_a_hint_source_is_routed_with_the_source_it_correlates_to(tmp_path: Path) -> None:
    file = tmp_path / "sources.yaml"
    file.write_text(
        "order: {kind: AUTHORITATIVE, secret_env: RE_SECRET_ORDER, event_id_field: id,"
        " key_field: ref}\n"
        "order_hint: {kind: HINT, secret_env: RE_SECRET_HINT, event_id_field: id,"
        " key_field: ref, correlation_source: order}\n"
    )
    secrets = {"RE_SECRET_ORDER": SecretStr("p"), "RE_SECRET_HINT": SecretStr("h")}
    registry = load_event_sources(file, secrets)
    authoritative, hint = registry.get("order"), registry.get("order_hint")
    assert authoritative is not None
    assert hint is not None
    assert (authoritative.kind, hint.kind) == (EventKind.AUTHORITATIVE, EventKind.HINT)
    assert (authoritative.secret, hint.secret) == (SecretStr("p"), SecretStr("h"))
    assert hint.correlation_source == "order"
    assert {s.name for s in registry.routed_by("order")} == {"order", "order_hint"}


def test_missing_file_means_no_sources_and_bad_config_raises(tmp_path: Path) -> None:
    assert load_event_sources(tmp_path / "absent.yaml", {}).names() == ()
    bad = tmp_path / "bad.yaml"
    bad.write_text("src: {kind: HINT, secret_env: NOT_A_SECRET, event_id_field: id, key_field: k}")
    with pytest.raises(EventSourceConfigError):
        load_event_sources(bad, {})
    missing_model = tmp_path / "model.yaml"
    missing_model.write_text(
        "src: {kind: HINT, secret_env: RE_SECRET_X, event_id_field: id, key_field: k,"
        " model: 'nowhere.models:Thing'}"
    )
    with pytest.raises(EventSourceConfigError):
        load_event_sources(missing_model, {})
