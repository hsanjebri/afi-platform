"""dalila_ontology settings: DALILA_ONTOLOGY_* variables, read from the environment and the repo-root .env."""
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from kernel.config import REPO_ROOT


class DalilaOntologySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DALILA_ONTOLOGY_", env_file=REPO_ROOT / ".env", extra="ignore")

    store: Literal["fuseki", "memory"] = "fuseki"
    fuseki_url: str = "http://fuseki:3030/ds"
    query_timeout_s: float = Field(default=10, gt=0)
    load_timeout_s: float = Field(default=60, gt=0)
    health_timeout_s: float = Field(default=2, gt=0)
    reasoner_timeout_s: float = Field(default=120, gt=0)
    reasoner_memory_mb: int = Field(default=1024, gt=0)

    @field_validator("fuseki_url")
    @classmethod
    def _check_fuseki_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https"):
            raise ValueError("fuseki_url must use http or https")
        if not parts.hostname:
            raise ValueError("fuseki_url must have a host")
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            raise ValueError("fuseki_url must not carry credentials")
        if parts.query or parts.fragment or "?" in value or "#" in value:
            raise ValueError("fuseki_url must not carry a query or a fragment")
        return value.rstrip("/")


@lru_cache
def get_ontology_settings() -> DalilaOntologySettings:
    return DalilaOntologySettings()
