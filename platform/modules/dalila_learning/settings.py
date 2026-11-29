"""dalila_learning settings: DALILA_LEARNING_* variables, read from the environment and the repo-root .env.

The safeguard bounds are floors and ceilings: configuration can only make them stricter.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class DalilaLearningSettings(BaseSettings):
    # A blank value means "not set": the default applies.
    model_config = SettingsConfigDict(
        env_prefix="DALILA_LEARNING_", env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True
    )

    store: Literal["db", "memory"] = "db"
    min_conversations: int = Field(5, ge=5, le=100)
    min_dates: int = Field(2, ge=2, le=30)
    min_consistency: float = Field(0.8, ge=0.8, le=1.0)  # compared as Fraction(str(value))
    max_publications: int = Field(10, ge=1, le=10)       # per Tunis date, cumulative
    retention_days: int = Field(30, ge=2, le=90)
    night_hour: int = Field(3, ge=0, le=23)
    night_minute: int = Field(15, ge=0, le=59)
    stale_run_minutes: int = Field(60, ge=5, le=720)


@lru_cache
def get_dalila_learning_settings() -> DalilaLearningSettings:
    return DalilaLearningSettings()
