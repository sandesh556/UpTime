"""Application settings, loaded from environment variables with sane defaults.

pydantic-settings matches env vars case-insensitively, so DATABASE_URL maps
to `database_url`, CHECK_TICK_SECONDS to `check_tick_seconds`, and so on.
Every field has a default so docker compose needs almost no configuration.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://uptime:uptime@db:5432/uptime"
    check_tick_seconds: int = 10
    default_check_interval_seconds: int = 60
    http_timeout_seconds: float = 10


settings = Settings()
