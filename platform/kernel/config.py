"""Shared settings, read from environment / .env (prefix RASSED_)."""
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RASSED_", env_file=REPO_ROOT / ".env", extra="ignore"
    )

    database_url: str = "postgresql+psycopg://rassed:rassed_local@localhost:5433/rassed"
    redis_url: str = "redis://localhost:6379/0"
    as_of: date | None = None  # None = today
    tender_source: Literal["db", "json"] = "db"
    data_dir: Path = Path("afi_data")
    rules_file: Path = Path("afi_data/rules/rules_draft.yaml")

    def path(self, p: Path) -> Path:
        return p if p.is_absolute() else REPO_ROOT / p

    @property
    def clean_dir(self) -> Path:
        return self.path(self.data_dir) / "clean"

    @property
    def raw_dir(self) -> Path:
        return self.path(self.data_dir) / "raw"

    @property
    def rules_path(self) -> Path:
        return self.path(self.rules_file)

    def today(self) -> date:
        return self.as_of or date.today()


@lru_cache
def get_settings() -> Settings:
    return Settings()
