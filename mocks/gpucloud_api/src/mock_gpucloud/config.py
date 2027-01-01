"""Mock settings (`MOCK_GPUCLOUD_*`; a `.env` file is read too).

The callback secret uses the engine's own variable name, `RE_SECRET_INSTANCE_OPERATION`, so
one `.env` serves both sides. Every default is a published development value.
"""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from connectors_gpucloud.settings import MOCK_API_TOKEN

DEV_CALLBACK_SECRET = "dev-instance-operation-secret"
ALL_SCENARIOS = "all"


class MockSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MOCK_GPUCLOUD_",
        env_file=".env",
        extra="ignore",
        frozen=True,
        populate_by_name=True,
    )

    public_url: str = Field(
        default="http://127.0.0.1:8081", description="Where `rengine mock` finds the running mock"
    )
    engine_url: str = Field(
        default="http://127.0.0.1:8080", description="Engine API that receives the callbacks"
    )
    api_token: SecretStr = Field(default=SecretStr(MOCK_API_TOKEN))
    callback_secret: SecretStr = Field(
        default=SecretStr(DEV_CALLBACK_SECRET), validation_alias="RE_SECRET_INSTANCE_OPERATION"
    )
    callback_timeout_s: float = Field(default=5.0, gt=0)
    restart_finishes_after_s: float | None = Field(
        default=8.0,
        ge=0,
        description="A restart succeeds on its own after this long, as in a live demo; empty: "
        "only the control API finishes it",
    )
    timeout_hang_s: float = Field(
        default=30.0, ge=0, description="How long a `timeout` fault holds the reply"
    )
    scenarios: list[str] = Field(
        default_factory=lambda: [ALL_SCENARIOS],
        description="Fixture ids loaded at start, together; `all` loads every bundled one",
    )
    cors_origins: list[str] = Field(
        default_factory=list, description="Browser origins that may call the mock"
    )
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["mock-gpucloud"],
        description="`Host` names the mock answers to besides localhost and 127.0.0.1; the "
        "default is its service name in docker compose",
    )
