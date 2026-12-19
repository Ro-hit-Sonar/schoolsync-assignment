from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Every setting comes from the environment (or a local .env file); nothing secret lives in the repo."""

    # The project's .env, wherever the service is started from.
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str
    test_database_url: str | None = None
    db_pool_min_size: int = 1
    db_pool_max_size: int = 10
    build_workers: int = 2  # background threads that run builds
    log_level: str = "INFO"
    # Which API key belongs to which school group. In production this would come from a secrets store.
    tenants_file: Path = ROOT / "seed" / "tenants.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
