"""Settings, read from the environment and validated at startup."""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"), env_ignore_empty=True, extra="ignore"
    )

    database_url: str = "postgresql+asyncpg://launchpad:launchpad@localhost:5432/launchpad"
    # Used to hash client addresses for rate limiting, so raw IPs are never stored.
    rate_limit_salt: SecretStr = SecretStr("development-only")

    # anthropic: API key. claude_code: a local, signed-in CLI. off: library only.
    model_gateway: Literal["auto", "anthropic", "claude_code", "off"] = Field(
        default="auto", validation_alias="LAUNCHPAD_GATEWAY"
    )
    anthropic_api_key: SecretStr | None = None
    model: str | None = Field(default=None, validation_alias="LAUNCHPAD_MODEL")

    embedded_worker: bool = True
    worker_concurrency: int = Field(default=2, ge=1, le=16)
    lease_seconds: int = Field(default=60, ge=10)

    runs_per_hour_per_client: int = Field(default=5, ge=1)
    runs_per_day_total: int = Field(default=60, ge=1)
    max_active_runs: int = Field(default=6, ge=1)
    # Number of proxies in front of the API that append to X-Forwarded-For. 0 ignores the header.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=4)

    # Set when all outbound traffic must go through a proxy that does its own DNS and filtering.
    egress_proxy: str | None = None
    probes_enabled: bool = True

    cors_origins: list[str] = ["http://localhost:3000"]
    log_json: bool = False

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, value: str) -> str:
        """Hosts hand out postgres:// URLs; SQLAlchemy needs the async driver named."""
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value.removeprefix(prefix)
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
