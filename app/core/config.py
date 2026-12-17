"""Environment-driven application configuration."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuration with safe defaults for local development."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="STOCKFLOW_", extra="ignore")

    database_url: str = "sqlite:///./stockflow.db"
    environment: str = "local"
    sales_lookback_days: int = Field(default=30, ge=1, le=365)
    min_history_days: int = Field(default=7, ge=1, le=365)
    review_period_days: int = Field(default=7, ge=1, le=90)
    fallback_daily_demand: float = Field(default=1.0, ge=0.0, le=1_000_000.0)
    auto_create_schema: bool = True


@lru_cache
def get_settings() -> Settings:
    """Return a single validated settings object for the process."""

    return Settings()
