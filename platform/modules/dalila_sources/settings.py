"""dalila_sources settings: DALILA_SOURCES_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class DalilaSourcesSettings(BaseSettings):
    # A blank value means "not set": the default applies.
    model_config = SettingsConfigDict(
        env_prefix="DALILA_SOURCES_", env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True
    )

    store: Literal["db", "memory"] = "db"
    file: Path | None = None  # source list; a relative path is read from the repository root
    connect_timeout_s: float = Field(10, gt=0)
    read_timeout_s: float = Field(20, gt=0)
    deadline_s: float = Field(60, gt=0)
    max_redirects: int = Field(3, gt=0)
    max_head_bytes: int = Field(65536, gt=0)
    max_html_bytes: int = Field(5 * 2**20, gt=0)
    max_pdf_bytes: int = Field(25 * 2**20, gt=0)
    max_text_chars: int = Field(1_000_000, gt=0)
    max_pdf_pages: int = Field(500, gt=0)
    extract_timeout_s: float = Field(60, gt=0)
    pdf_memory_mb: int = Field(1024, gt=0)
    user_agent: str = "AFI-Dalila-SourcesReader/1.0"

    @property
    def file_path(self) -> Path | None:
        """The configured file as an absolute path (a relative one is resolved against the repository root)."""
        if self.file is None:
            return None
        return self.file if self.file.is_absolute() else REPO_ROOT / self.file


@lru_cache
def get_dalila_sources_settings() -> DalilaSourcesSettings:
    return DalilaSourcesSettings()
