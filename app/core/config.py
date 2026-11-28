"""Application configuration loaded from environment variables."""
from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the aviasubsidy-tracker service."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_env: str = "development"
    app_log_level: str = "INFO"

    # PostgreSQL
    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "aviasubsidy"
    postgres_user: str = "aviasubsidy"
    postgres_password: str = "aviasubsidy"

    # Full engine URL override. When set (e.g. ``sqlite+aiosqlite:///./local.db``
    # for a no-Docker local run), it wins over the ``postgres_*`` parts.
    database_url: str | None = None

    @property
    def db_url(self) -> str:
        """Effective engine URL for SQLAlchemy (async driver included)."""
        if self.database_url:
            return self.database_url
        return (
            f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    # Redis / Celery
    redis_host: str = "redis"
    redis_port: int = 6379
    redis_db: int = 0
    celery_broker_url: str = "redis://redis:6379/0"
    celery_result_backend: str = "redis://redis:6379/1"

    # Telegram
    telegram_bot_token: str = "CHANGE_ME"

    # HTTP scraping
    http_user_agent: str = (
        "aviasubsidy-tracker/0.1 (coursework; +https://github.com/aviasubsidy-tracker)"
    )
    http_timeout_sec: float = 20.0
    http_max_retries: int = 3
    http_rate_limit_rps: float = 1.0

    # Scheduler
    parser_interval_min: int = 30


def get_settings() -> Settings:
    """Return a cached settings instance.

    The function is cheap to call repeatedly — settings are loaded once per
    process from the environment / .env file.
    """
    return Settings()


settings = get_settings()
