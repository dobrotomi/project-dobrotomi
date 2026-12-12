"""Configuration module following 12-Factor App principles."""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = Field(default="FxGuard", alias="APP_NAME")
    app_env: str = Field(default="development", alias="APP_ENV")
    app_version: str = Field(default="1.1.0", alias="APP_VERSION")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    database_url: str = Field(
        default="sqlite:///./fxguard_local.db",
        alias="DATABASE_URL",
    )
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        alias="REDIS_URL",
    )

    fx_provider_url: str = Field(
        default="https://api.frankfurter.app",
        alias="FX_PROVIDER_URL",
    )
    fx_base_currency: str = Field(default="EUR", alias="FX_BASE_CURRENCY")
    fx_supported_currencies: str = Field(
        default="EUR,USD,HUF,GBP,CHF",
        alias="FX_SUPPORTED_CURRENCIES",
    )
    fx_cache_ttl_seconds: int = Field(default=300, alias="FX_CACHE_TTL_SECONDS")
    fx_cb_failure_threshold: int = Field(default=3, alias="FX_CB_FAILURE_THRESHOLD")
    fx_cb_recovery_timeout_seconds: int = Field(
        default=30,
        alias="FX_CB_RECOVERY_TIMEOUT_SECONDS",
    )

    worker_poll_interval_seconds: int = Field(default=30, alias="WORKER_POLL_INTERVAL_SECONDS")
    alert_webhook_url: str = Field(
        default="http://localhost:8000/api/v1/internal/webhook-sink",
        alias="ALERT_WEBHOOK_URL",
    )

    @property
    def supported_currencies_list(self) -> list[str]:
        """Return parsed list of uppercase currency codes."""
        return [c.strip().upper() for c in self.fx_supported_currencies.split(",") if c.strip()]


settings = Settings()
