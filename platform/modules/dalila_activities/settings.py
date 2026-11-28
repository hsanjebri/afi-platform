"""dalila_activities settings: DALILA_ACTIVITIES_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT

PACKAGED_CONFIG = Path(__file__).parent / "config" / "activities.yaml"


class DalilaActivitiesSettings(BaseSettings):
    # A blank value means "not set": the default applies.
    model_config = SettingsConfigDict(
        env_prefix="DALILA_ACTIVITIES_", env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True
    )

    store: Literal["db", "memory"] = "db"
    documents_dir: Path | None = None  # where a person puts the specification files; a relative path is from REPO_ROOT
    config_file: Path | None = None  # None: the packaged config/activities.yaml; a relative path is from REPO_ROOT
    max_pdf_bytes: int = Field(25 * 2**20, gt=0)
    max_pdf_pages: int = Field(300, gt=0)
    max_text_chars: int = Field(1_000_000, gt=0)
    extract_timeout_s: float = Field(60, gt=0)
    pdf_memory_mb: int = Field(1024, gt=0)
    min_page_chars: int = Field(20, gt=0)
    ocr_engine: Literal["none"] = "none"

    def config_path(self) -> Path:
        """The vocabulary file: the packaged one, or the configured one (relative paths resolve against the repo root)."""
        if self.config_file is None:
            return PACKAGED_CONFIG
        return self.config_file if self.config_file.is_absolute() else REPO_ROOT / self.config_file

    def documents_path(self) -> Path | None:
        """The documents folder as an absolute path, or None when not configured."""
        if self.documents_dir is None:
            return None
        return self.documents_dir if self.documents_dir.is_absolute() else REPO_ROOT / self.documents_dir


@lru_cache
def get_settings() -> DalilaActivitiesSettings:
    return DalilaActivitiesSettings()
