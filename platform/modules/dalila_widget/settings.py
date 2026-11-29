"""dalila_widget settings: DALILA_WIDGET_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class DalilaWidgetSettings(BaseSettings):
    # A blank value means "not set": the default applies.
    model_config = SettingsConfigDict(
        env_prefix="DALILA_WIDGET_", env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True
    )

    store: Literal["db", "memory"] = "db"
    limiter: Literal["redis", "memory"] = "redis"
    default_rate_limit: int = Field(30, ge=1, le=600)  # requests a minute for a key without its own limit
    legacy_origin_rate_limit: int = Field(10, ge=1, le=600)  # requests a minute for a key flagged legacy_origin_only
    max_body_bytes: int = Field(8192, gt=0)


@lru_cache
def get_settings() -> DalilaWidgetSettings:
    return DalilaWidgetSettings()
