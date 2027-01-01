"""The connector's own settings (`GPUCLOUD_*`; a `.env` file is read too). The defaults point
at the local mock API (`mock_gpucloud`, port 8081) and hold no secret."""

from typing import Final

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

MOCK_BASE_URL: Final = "http://127.0.0.1:8081"
MOCK_API_TOKEN: Final = "mock-gpucloud-token"
"""The mock API's published token; not a secret."""


class GpuCloudSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GPUCLOUD_", env_file=".env", extra="ignore", frozen=True
    )

    base_url: AnyHttpUrl = Field(
        default=AnyHttpUrl(MOCK_BASE_URL), description="Origin of the Akasha Compute support API"
    )
    api_token: SecretStr = Field(
        default=SecretStr(MOCK_API_TOKEN), description="Bearer token of the support API"
    )
    connect_timeout_s: float = Field(default=3.0, gt=0)
    environment: str | None = Field(
        default=None,
        pattern=r"^[a-z][a-z0-9_-]{0,31}$",
        description="Badge on the builder's Connections page (staging, prod, ...)",
    )

    @property
    def uses_mock_token(self) -> bool:
        return self.api_token.get_secret_value() == MOCK_API_TOKEN

    def reported_environment(self) -> str | None:
        """`GPUCLOUD_ENVIRONMENT`, else `mock` while the token is the mock's own."""
        if self.environment is not None:
            return self.environment
        return "mock" if self.uses_mock_token else None
