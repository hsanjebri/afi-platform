"""dalila_learning settings: DALILA_LEARNING_* variables, read from the environment and the repo `.env`.

Settings may only make the safeguards stricter: the lower bounds below are the anti-poisoning rules
(`recommendation`), enforced by the field constraints, so no configuration can weaken them.
"""
from fractions import Fraction
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT
from modules.dalila_learning.contract import (
    CONSISTENCY_DEN,
    CONSISTENCY_NUM,
    MAX_PUBLICATIONS_PER_NIGHT,
    MIN_CONVERSATIONS,
    MIN_DATES,
)


class DalilaLearningSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DALILA_LEARNING_", env_file=REPO_ROOT / ".env", extra="ignore")

    store: Literal["sql", "memory"] = "sql"
    min_conversations: int = Field(MIN_CONVERSATIONS, ge=MIN_CONVERSATIONS, le=1000)
    min_dates: int = Field(MIN_DATES, ge=MIN_DATES, le=365)
    max_publications: int = Field(MAX_PUBLICATIONS_PER_NIGHT, ge=1, le=MAX_PUBLICATIONS_PER_NIGHT)
    consistency_min: float = Field(CONSISTENCY_NUM / CONSISTENCY_DEN, ge=CONSISTENCY_NUM / CONSISTENCY_DEN, le=1.0)
    hour: int = Field(3, ge=0, le=23)       # Africa/Tunis wall clock of the night run
    minute: int = Field(15, ge=0, le=59)

    @property
    def consistency(self) -> Fraction:
        """The threshold as an exact fraction: shares are compared in `Fraction`, never in floating point."""
        return Fraction(self.consistency_min).limit_denominator(1000)


@lru_cache
def get_learning_settings() -> DalilaLearningSettings:
    return DalilaLearningSettings()
