"""What the extension hook gives graphs, and the connector's own settings."""

import pytest
from pydantic import SecretStr

from connectors_gpucloud.connector import build_connector
from connectors_gpucloud.extension import install
from connectors_gpucloud.settings import GpuCloudSettings
from engine.graph.extensions import GraphExtensions


@pytest.fixture
def extensions() -> GraphExtensions:
    ext = GraphExtensions()
    install(ext)
    return ext


@pytest.mark.parametrize(
    ("value", "accepted"),
    [
        ("AK-1001", True),
        ("ak-1001", True),
        ("asha.verma@example.com", True),
        ("555 010 0001", True),
        ("my server is slow", False),
        ("12", False),
        (7, False),
    ],
)
def test_customer_identifiers(extensions: GraphExtensions, value: object, accepted: bool) -> None:
    check = extensions.functions.get("gpucloud.is_customer_identifier")
    assert check is not None
    assert check.impl(value) is accepted


def test_what_a_customer_says_never_counts_as_who_they_are(extensions: GraphExtensions) -> None:
    assert extensions.vocabulary.confirmed_customer_entry() is None
    named = extensions.vocabulary.get("named_account")
    assert named is not None
    assert named.pii


async def test_the_connection_says_when_it_is_the_mock() -> None:
    mock = build_connector(GpuCloudSettings(_env_file=None))
    real = build_connector(GpuCloudSettings(_env_file=None, api_token=SecretStr("another")))
    assert mock.connection_description().environment == "mock"
    assert real.connection_description().environment is None
    await mock.aclose()
    await real.aclose()
