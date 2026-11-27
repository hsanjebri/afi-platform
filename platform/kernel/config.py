"""Shared settings, read from environment / .env at the repo root.

Shared platform settings use standard names (DATABASE_URL, REDIS_URL, AS_OF; Railway sets DATABASE_URL).
Product settings live in a namespaced class: RassedSettings reads the RASSED_ prefix; Dalila adds
DalilaSettings with DALILA_ when it has settings. The old RASSED_DATABASE_URL, RASSED_REDIS_URL and
RASSED_AS_OF names still work but are deprecated.
"""
import logging
import os
import warnings
from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]  # platform/kernel/config.py -> repo root

log = logging.getLogger(__name__)

# legacy env name -> neutral env name
LEGACY_ENV: dict[str, str] = {
    "RASSED_DATABASE_URL": "DATABASE_URL",
    "RASSED_REDIS_URL": "REDIS_URL",
    "RASSED_AS_OF": "AS_OF",
}


def resolve(p: Path) -> Path:
    """Relative paths are resolved against the repo root."""
    return p if p.is_absolute() else REPO_ROOT / p


def legacy_env_names(environ: Mapping[str, str]) -> list[tuple[str, str]]:
    """(legacy, neutral) pairs where the legacy name is set and the neutral one is not."""
    return [(old, new) for old, new in LEGACY_ENV.items() if old in environ and new not in environ]


class RassedSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RASSED_", env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True
    )

    tender_source: Literal["db", "json"] = "db"
    data_dir: Path = Path("data/rassed")
    rules_file: Path = Path("data/rassed/rules/rules_draft.yaml")

    @property
    def clean_dir(self) -> Path:
        return resolve(self.data_dir) / "clean"

    @property
    def raw_dir(self) -> Path:
        return resolve(self.data_dir) / "raw"

    @property
    def rules_path(self) -> Path:
        return resolve(self.rules_file)



class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True)

    database_url: str = Field("postgresql+psycopg://afi:afi_local@localhost:5433/afi",
                              validation_alias=AliasChoices("DATABASE_URL", "RASSED_DATABASE_URL"))
    redis_url: str = Field("redis://localhost:6379/0",
                           validation_alias=AliasChoices("REDIS_URL", "RASSED_REDIS_URL"))
    events_transport: Literal["memory", "redis"] = Field("redis", validation_alias="EVENTS_TRANSPORT")
    events_stream: str = Field("afi:events", min_length=1, validation_alias="EVENTS_STREAM")
    events_maxlen: int = Field(10_000, ge=1, validation_alias="EVENTS_MAXLEN")
    as_of: date | None = Field(None, validation_alias=AliasChoices("AS_OF", "RASSED_AS_OF"))  # None = today
    rassed: RassedSettings = Field(default_factory=RassedSettings)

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
        return resolve(p)

    # Forwarding properties: kept for existing readers; new code reads `settings.rassed`.
    @property
    def tender_source(self) -> str:
        return self.rassed.tender_source

    @property
    def clean_dir(self) -> Path:
        return self.rassed.clean_dir

    @property
    def raw_dir(self) -> Path:
        return self.rassed.raw_dir

    @property
    def rules_path(self) -> Path:
        return self.rassed.rules_path

    def today(self) -> date:
        return self.as_of or date.today()


@lru_cache
def get_settings() -> Settings:
    for legacy, neutral in legacy_env_names(os.environ):
        msg = f"{legacy} is deprecated, use {neutral}"
        warnings.warn(msg, DeprecationWarning, stacklevel=2)
        log.warning(msg)
    return Settings()
