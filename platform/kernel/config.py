"""Shared settings, read from environment / .env at the repo root.

Shared platform settings use standard names (DATABASE_URL, REDIS_URL; Railway sets DATABASE_URL).
Rassed-specific settings use the RASSED_ prefix.
"""
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]  # platform/kernel/config.py -> repo root


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RASSED_", env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True
    )

    # shared
    database_url: str = Field("postgresql+psycopg://rassed:rassed_local@localhost:5433/rassed",
                              validation_alias=AliasChoices("DATABASE_URL", "RASSED_DATABASE_URL"))
    redis_url: str = Field("redis://localhost:6379/0",
                           validation_alias=AliasChoices("REDIS_URL", "RASSED_REDIS_URL"))
    # Rassed
    as_of: date | None = None  # None = today
    tender_source: Literal["db", "json"] = "db"
    data_dir: Path = Path("data/rassed")
    rules_file: Path = Path("data/rassed/rules/rules_draft.yaml")

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        # hosting providers give postgres:// or postgresql://; SQLAlchemy needs the psycopg 3 driver
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @field_validator("as_of", mode="before")
    @classmethod
    def _empty_as_none(cls, v):
        return None if v == "" else v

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
