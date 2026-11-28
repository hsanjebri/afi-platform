"""proc_watch settings: WATCH_* variables, read from the environment and the repo-root .env.

A blank value means "not set": a disabled watch starts with every WATCH_* variable blank or absent.
"""
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class WatchSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WATCH_", env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True)

    enabled: bool = False
    listing_url: str | None = None
    page_param: str = Field("page", pattern=r"^[a-z_]{1,20}$")
    max_pages: int = Field(3, ge=1, le=20)
    run_seconds: float = Field(120, gt=0, le=900)
    fetch_seconds: float = Field(20, gt=0, le=60)
    read_seconds: float = Field(10, gt=0, le=60)
    page_bytes: int = Field(2_000_000, ge=10_000, le=10_000_000)
    stale_hours: int = Field(36, ge=1, le=168)
    summary_seconds: int = Field(20, ge=1, le=60)
    max_summaries: int = Field(20, ge=0, le=200)
    store: Literal["db", "memory"] = "db"

    @field_validator("listing_url", mode="before")
    @classmethod
    def _listing_url(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("listing_url must be a string")
        value = value.strip()
        if not value:
            return None
        try:
            parts = urlsplit(value)
            host = parts.hostname
            parts.port  # a malformed port raises ValueError
        except ValueError as exc:
            raise ValueError("listing_url is not a valid URL") from exc
        if parts.scheme != "https":
            raise ValueError("listing_url must be https")
        if not host:
            raise ValueError("listing_url must have a host")
        if "@" in parts.netloc:
            raise ValueError("listing_url must not carry userinfo")
        if parts.query or "?" in value:
            raise ValueError("listing_url must not carry a query")
        if parts.fragment or "#" in value:
            raise ValueError("listing_url must not carry a fragment")
        return value

    @model_validator(mode="after")
    def _read_within_fetch(self):
        if self.read_seconds > self.fetch_seconds:
            raise ValueError("read_seconds must not exceed fetch_seconds")
        return self

    @property
    def allowed_host(self) -> str | None:
        if not self.listing_url:
            return None
        host = urlsplit(self.listing_url).hostname
        return host.lower() if host else None


@lru_cache
def get_watch_settings() -> WatchSettings:
    return WatchSettings()
