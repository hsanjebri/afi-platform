"""proc_conversation settings: CONVERSATION_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class ConversationSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CONVERSATION_", env_file=REPO_ROOT / ".env", extra="ignore")

    store: Literal["redis", "memory"] = "redis"
    ttl_minutes: int = Field(30, ge=1, le=1440)
    timeout_s: float = Field(0.2, gt=0, le=2)


@lru_cache
def get_conversation_settings() -> ConversationSettings:
    return ConversationSettings()
