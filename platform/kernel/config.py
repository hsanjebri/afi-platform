"""Shared settings, read from environment / .env at the repo root.

Shared platform settings use standard names (DATABASE_URL, REDIS_URL, AS_OF; Railway sets DATABASE_URL).
Product settings live in a namespaced class: RassedSettings reads the RASSED_ prefix; Dalila adds
DalilaSettings with DALILA_ when it has settings. The old RASSED_DATABASE_URL, RASSED_REDIS_URL and
RASSED_AS_OF names still work but are deprecated.
"""
import logging
import os
import warnings
from collections.abc import Mapping
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]  # platform/kernel/config.py -> repo root

log = logging.getLogger(__name__)

# legacy env name -> neutral env name
LEGACY_ENV: dict[str, str] = {
    "RASSED_DATABASE_URL": "DATABASE_URL",
    "RASSED_REDIS_URL": "REDIS_URL",
    "RASSED_AS_OF": "AS_OF",
}


def resolve(p: Path) -> Path:
    """Relative paths are resolved against the repo root."""
    return p if p.is_absolute() else REPO_ROOT / p


def legacy_env_names(environ: Mapping[str, str]) -> list[tuple[str, str]]:
    """(legacy, neutral) pairs where the legacy name is set and the neutral one is not."""
    return [(old, new) for old, new in LEGACY_ENV.items() if old in environ and new not in environ]


class RassedSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RASSED_", env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True
    )

    tender_source: Literal["db", "json"] = "db"
    data_dir: Path = Path("data/rassed")
    rules_file: Path = Path("data/rassed/rules/rules_draft.yaml")

    @property
    def clean_dir(self) -> Path:
        return resolve(self.data_dir) / "clean"

    @property
    def raw_dir(self) -> Path:
        return resolve(self.data_dir) / "raw"

    @property
    def rules_path(self) -> Path:
        return resolve(self.rules_file)


def _blank_as_none(v):
    return None if v is None or (isinstance(v, str) and not v.strip()) else v


class InferenceSettings(BaseSettings):
    """Inference gateway settings. The key is a secret; errors never echo the input values."""

    model_config = SettingsConfigDict(
        env_prefix="INFERENCE_", env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True,
        hide_input_in_errors=True,
    )

    registry_file: Path | None = None  # None = the registry.yaml shipped with the module
    lunaroute_base_url: str | None = Field(None, validation_alias=AliasChoices("LUNAROUTE_BASE_URL", "lunaroute_base_url"))
    lunaroute_api_key: SecretStr | None = Field(None, validation_alias=AliasChoices("LUNAROUTE_API_KEY", "lunaroute_api_key"))
    ollama_base_url: str | None = Field(None, validation_alias=AliasChoices("OLLAMA_BASE_URL", "ollama_base_url"))
    # fallback providers (#16): present and disabled in the registry; the names carry no INFERENCE_ prefix
    anthropic_base_url: str | None = Field(
        None, validation_alias=AliasChoices("ANTHROPIC_BASE_URL", "anthropic_base_url"))
    anthropic_api_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("ANTHROPIC_API_KEY", "anthropic_api_key"))
    openai_base_url: str | None = Field(
        None, validation_alias=AliasChoices("OPENAI_BASE_URL", "openai_base_url"))
    openai_api_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("OPENAI_API_KEY", "openai_api_key"))
    local_hosts: str = ""  # comma-separated host names; read through local_host_names
    allow_fake: bool = False

    cache_enabled: bool = True
    cache_ttl_s: float = Field(86400, gt=0)
    cache_timeout_s: float = Field(0.2, gt=0)
    cache_breaker_s: float = Field(30.0, gt=0)

    # concurrency caps (#23): the shared limiter lives in Redis, with a per-process fallback
    limiter_redis_enabled: bool = True
    limiter_timeout_s: float = Field(0.2, gt=0)
    limiter_breaker_s: float = Field(30.0, gt=0)
    lease_margin_s: float = Field(5.0, gt=0)  # a lease outlives its call by this much, then expires by itself

    guards_timeout_s: float = Field(2.0, gt=0)
    guards_breaker_s: float = Field(30.0, ge=0)
    guards_workers: int = Field(4, ge=1, le=32)

    meter: Literal["sql", "memory", "off"] = "sql"
    meter_queue_max: int = Field(10_000, ge=1)
    meter_flush_interval_s: float = Field(1.0, gt=0)
    meter_statement_timeout_ms: int = Field(2000, ge=1)

    # Call recording (#21): on by default, in AFI's own database, redacted before storage.
    recording_enabled: bool = True
    recording_store: Literal["sql", "memory"] = "sql"
    recording_queue_max: int = Field(10_000, ge=1)
    recording_statement_timeout_ms: int = Field(2000, ge=1)
    recording_retention_days: int = Field(30, ge=1)
    replay_reports_dir: Path | None = None  # None = platform/reports/replay

    live_connect_s: float = Field(3, gt=0)
    live_read_s: float = Field(20, gt=0)
    live_attempt_s: float = Field(25, gt=0)
    live_call_s: float = Field(60, gt=0)
    live_max_attempts: int = Field(2, ge=1)
    live_backoff_s: float = Field(0.25, gt=0)

    background_connect_s: float = Field(5, gt=0)
    background_read_s: float = Field(90, gt=0)
    background_attempt_s: float = Field(120, gt=0)
    background_call_s: float = Field(600, gt=0)
    background_max_attempts: int = Field(3, ge=1)
    background_backoff_s: float = Field(2.0, gt=0)

    azure_speech_region: str | None = Field(
        None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_REGION", "AZURE_SPEECH_REGION"),
        pattern=r"^[a-z0-9]{2,32}$")
    azure_speech_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("INFERENCE_AZURE_SPEECH_KEY", "AZURE_SPEECH_KEY"))
    tapra_api_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("INFERENCE_TAPRA_API_KEY", "TAPRA_API_KEY"))

    # Cohere transcription: the trial key is capped per month; a reserve is kept for the demonstration day
    cohere_api_key: SecretStr | None = Field(
        None, validation_alias=AliasChoices("INFERENCE_COHERE_API_KEY", "COHERE_API_KEY"))
    cohere_monthly_calls: int = Field(1000, ge=0)
    cohere_reserve_calls: int = Field(100, ge=0)
    cohere_use_reserve: bool = False  # switch on for the demonstration day only

    @field_validator("registry_file", "lunaroute_base_url", "lunaroute_api_key", "ollama_base_url",
                     "anthropic_base_url", "anthropic_api_key", "openai_base_url", "openai_api_key",
                     "azure_speech_region", "azure_speech_key", "cohere_api_key", "tapra_api_key",
                     mode="before")
    @classmethod
    def _empty_as_none(cls, v):
        return _blank_as_none(v)

    @field_validator("lunaroute_base_url", "ollama_base_url", "anthropic_base_url", "openai_base_url")
    @classmethod
    def _plain_http_url(cls, v: str | None) -> str | None:
        if v is None:
            return None
        # scheme and host are not coupled here: that check runs on the resolved address at call time
        try:
            parts = urlsplit(v.strip())
            host, _ = parts.hostname, parts.port
        except ValueError:
            raise ValueError("not a valid URL") from None
        if parts.scheme not in ("http", "https") or not host:
            raise ValueError("a base URL must be http or https and have a host")
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            raise ValueError("a base URL must not carry user info")
        if parts.query or parts.fragment or "?" in v or "#" in v:
            raise ValueError("a base URL must not carry a query or a fragment")
        return v.strip()

    @model_validator(mode="after")
    def _attempt_within_call(self):
        for lane in ("live", "background"):
            if getattr(self, f"{lane}_attempt_s") > getattr(self, f"{lane}_call_s"):
                raise ValueError(f"{lane}_attempt_s must not exceed {lane}_call_s")
        return self

    @property
    def local_host_names(self) -> tuple[str, ...]:
        names = (h.strip().lower().rstrip(".") for h in self.local_hosts.split(","))
        return tuple(h for h in names if h)

    @property
    def registry_path(self) -> Path:
        if self.registry_file is None:
            return REPO_ROOT / "platform/modules/inference/registry.yaml"
        return resolve(self.registry_file)


class TraceSettings(BaseSettings):
    """Langfuse export (#20). Off by default; the keys are secrets and never echoed in an error or a repr."""

    model_config = SettingsConfigDict(
        env_prefix="LANGFUSE_", env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True,
        hide_input_in_errors=True,
    )

    enabled: bool = False
    host: str | None = None
    public_key: SecretStr | None = None
    secret_key: SecretStr | None = None
    lookback_hours: int = Field(24, ge=1, le=168)  # meter rows older than this are never exported
    batch_size: int = Field(100, ge=1, le=1000)  # rows per export run
    payload_ttl_hours: int = Field(24, ge=1, le=168)  # redacted text kept at most this long

    @field_validator("host", "public_key", "secret_key", mode="before")
    @classmethod
    def _empty_as_none(cls, v):
        return _blank_as_none(v)

    @field_validator("host")
    @classmethod
    def _plain_http_host(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            parts = urlsplit(v.strip())
            host, _ = parts.hostname, parts.port
        except ValueError:
            raise ValueError("not a valid URL") from None
        if parts.scheme not in ("http", "https") or not host:
            raise ValueError("the host must be http or https and have a host name")
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            raise ValueError("the host must not carry user info")
        if parts.query or parts.fragment or "?" in v or "#" in v:
            raise ValueError("the host must not carry a query or a fragment")
        return v.strip().rstrip("/")

    @model_validator(mode="after")
    def _complete_when_enabled(self):
        if self.enabled and not (self.host and self.public_key and self.secret_key):
            raise ValueError("LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are required when enabled")
        return self


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore", populate_by_name=True)

    database_url: str = Field("postgresql+psycopg://afi:afi_local@localhost:5433/afi",
                              validation_alias=AliasChoices("DATABASE_URL", "RASSED_DATABASE_URL"))
    redis_url: str = Field("redis://localhost:6379/0",
                           validation_alias=AliasChoices("REDIS_URL", "RASSED_REDIS_URL"))
    events_transport: Literal["memory", "redis"] = Field("redis", validation_alias="EVENTS_TRANSPORT")
    events_stream: str = Field("afi:events", min_length=1, validation_alias="EVENTS_STREAM")
    events_maxlen: int = Field(10_000, ge=1, validation_alias="EVENTS_MAXLEN")
    audit_store: Literal["db", "memory"] = Field("db", validation_alias="AUDIT_STORE")
    drafts_store: Literal["db", "memory"] = Field("db", validation_alias="DRAFTS_STORE")
    execution_store: Literal["db", "memory"] = Field("db", validation_alias="EXECUTION_STORE")
    legal_store: Literal["db", "memory"] = Field("db", validation_alias="LEGAL_STORE")
    rules_store: Literal["db", "memory"] = Field("db", validation_alias="RULES_STORE")
    as_of: date | None = Field(None, validation_alias=AliasChoices("AS_OF", "RASSED_AS_OF"))  # None = today
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field("INFO", validation_alias="AFI_LOG_LEVEL")
    telemetry_traces: Literal["none", "console", "otlp"] = Field("none", validation_alias="AFI_TELEMETRY_TRACES")
    telemetry_metrics: Literal["none", "console", "otlp"] = Field("none", validation_alias="AFI_TELEMETRY_METRICS")
    rassed: RassedSettings = Field(default_factory=RassedSettings)
    inference: InferenceSettings = Field(default_factory=InferenceSettings)
    trace: TraceSettings = Field(default_factory=TraceSettings)

    @field_validator("database_url")
    @classmethod
    def _psycopg_driver(cls, v: str) -> str:
        # hosting providers give postgres:// or postgresql://; SQLAlchemy needs the psycopg 3 driver
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @field_validator("as_of", mode="before")
    @classmethod
    def _empty_as_none(cls, v):
        return None if v == "" else v

    def path(self, p: Path) -> Path:
        return resolve(p)

    # Forwarding properties: kept for existing readers; new code reads `settings.rassed`.
    @property
    def tender_source(self) -> str:
        return self.rassed.tender_source

    @property
    def clean_dir(self) -> Path:
        return self.rassed.clean_dir

    @property
    def raw_dir(self) -> Path:
        return self.rassed.raw_dir

    @property
    def rules_path(self) -> Path:
        return self.rassed.rules_path

    def today(self) -> date:
        return self.as_of or date.today()


@lru_cache
def get_settings() -> Settings:
    for legacy, neutral in legacy_env_names(os.environ):
        warnings.warn(f"{legacy} is deprecated, use {neutral}", DeprecationWarning, stacklevel=2)
        log.warning("%s is deprecated, use %s", legacy, neutral)
    return Settings()
