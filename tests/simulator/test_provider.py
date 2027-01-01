"""The tenant boundary: which provider the simulator uses, and what the bundled one refuses."""

import pytest

from connectors_gpucloud.settings import GpuCloudSettings
from simulator.provider import configured_provider, load_provider
from simulator.tenants import gpucloud


def test_the_bundled_tenant_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIM_PROVIDER", raising=False)

    assert configured_provider() is gpucloud.provider


def test_the_provider_is_chosen_by_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIM_PROVIDER", "simulator.tenants.gpucloud:nothing")

    with pytest.raises(AttributeError, match="nothing"):
        configured_provider()


def test_a_provider_path_needs_an_attribute() -> None:
    with pytest.raises(ValueError, match="SIM_PROVIDER"):
        load_provider("simulator.tenants.gpucloud")


def test_a_connected_test_never_uses_the_mocks_token() -> None:
    with pytest.raises(ValueError, match="GPUCLOUD_API_TOKEN"):
        gpucloud.GpuCloudLiveBackend(GpuCloudSettings(_env_file=None))
