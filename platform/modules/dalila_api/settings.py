"""dalila_api settings: DALILA_API_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class DalilaApiSettings(BaseSettings):
    # A blank value means "not set": the default applies.
    model_config = SettingsConfigDict(
        env_prefix="DALILA_API_", env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True
    )

    limiter: Literal["redis", "memory"] = "redis"
    stream_chunk_chars: int = Field(48, ge=1, le=500)  # SSE delta size, computed by code


@lru_cache
def get_settings() -> DalilaApiSettings:
    return DalilaApiSettings()
