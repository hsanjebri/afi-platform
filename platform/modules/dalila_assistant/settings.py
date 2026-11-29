"""dalila_assistant settings: DALILA_ASSISTANT_* variables, read from the environment and the repo `.env`.

No key and no URL with a credential is written here: the Redis URL is the platform one, from `kernel.config`.
"""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT

DEFAULT_TTL_S = 1800   # `internal`: half an hour of idle time, the same default as the guided conversation


class DalilaAssistantSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DALILA_ASSISTANT_", env_file=REPO_ROOT / ".env",
                                      extra="ignore")

    store: Literal["redis", "memory"] = "redis"
    ttl_s: int = Field(DEFAULT_TTL_S, ge=1, le=86_400)
    timeout_s: float = Field(0.2, gt=0, le=2)


@lru_cache
def get_dalila_assistant_settings() -> DalilaAssistantSettings:
    return DalilaAssistantSettings()
