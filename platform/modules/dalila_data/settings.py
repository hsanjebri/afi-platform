"""dalila_data settings: DALILA_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class DalilaSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DALILA_", env_file=REPO_ROOT / ".env", extra="ignore")

    source: Literal["imported"] = "imported"
    knowledge_edit_store: Literal["db", "memory"] = "db"
    dump_file: Path = Path("data/dalila/afi.sql")

    def dump_path(self) -> Path:
        """Absolute path of the dump; a relative `dump_file` resolves against the repository root."""
        return self.dump_file if self.dump_file.is_absolute() else REPO_ROOT / self.dump_file


@lru_cache
def get_dalila_settings() -> DalilaSettings:
    return DalilaSettings()
