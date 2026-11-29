import os
from datetime import date

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from kernel.config import REPO_ROOT, RassedSettings, Settings, get_settings, legacy_env_names


def _isolate(monkeypatch):
    for name in ("DATABASE_URL", "REDIS_URL", "AS_OF", "EVENTS_TRANSPORT", "EVENTS_STREAM", "EVENTS_MAXLEN", "AUDIT_STORE", *[k for k in os.environ if k.startswith("RASSED_")]):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setitem(RassedSettings.model_config, "env_file", None)


@pytest.fixture
def isolated(monkeypatch):
    _isolate(monkeypatch)
    return monkeypatch


def test_isolation_ignores_dotenv(monkeypatch, tmp_path):
    dotenv = tmp_path / ".env"
    dotenv.write_text("RASSED_TENDER_SOURCE=json\nAS_OF=2000-01-01\n")
    _isolate(monkeypatch)
    monkeypatch.setitem(Settings.model_config, "env_file", dotenv)
    monkeypatch.setitem(RassedSettings.model_config, "env_file", dotenv)
    s = Settings()
    assert s.rassed.tender_source == "json"
    assert s.as_of == date(2000, 1, 1)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setitem(RassedSettings.model_config, "env_file", None)
    s = Settings()
    assert s.rassed.tender_source == "db"
    assert s.as_of is None


def test_default_database_is_neutral(isolated):
    url = make_url(Settings(_env_file=None).database_url)
    assert url.database == "afi"
    assert url.username == "afi"
    assert "rassed" not in url.render_as_string(hide_password=False)


def test_shared_settings_have_no_product_prefix(isolated):
    assert not Settings.model_config.get("env_prefix")
    assert set(Settings.model_fields) == {
        "database_url", "redis_url", "events_transport", "events_stream", "events_maxlen", "audit_store", "as_of",
        "rassed", "inference", "drafts_store", "execution_store",
        "legal_store", "rules_store",
        "log_level", "telemetry_traces", "telemetry_metrics", "trace",
    }


def test_event_settings_defaults(isolated):
    s = Settings(_env_file=None)
    assert s.events_transport == "redis"
    assert s.events_stream == "afi:events"
    assert s.events_maxlen == 10_000


def test_event_settings_from_env(isolated):
    isolated.setenv("EVENTS_TRANSPORT", "memory")
    isolated.setenv("EVENTS_STREAM", "custom:events")
    isolated.setenv("EVENTS_MAXLEN", "500")
    s = Settings(_env_file=None)
    assert s.events_transport == "memory"
    assert s.events_stream == "custom:events"
    assert s.events_maxlen == 500


@pytest.mark.parametrize("value", ["kafka", "", "REDIS"])
def test_event_transport_rejects_unknown(isolated, value):
    isolated.setenv("EVENTS_TRANSPORT", value)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_event_stream_rejects_empty(isolated):
    isolated.setenv("EVENTS_STREAM", "")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_event_maxlen_bounds(isolated):
    for bad in ("0", "-1"):
        isolated.setenv("EVENTS_MAXLEN", bad)
        with pytest.raises(ValidationError):
            Settings(_env_file=None)
    isolated.setenv("EVENTS_MAXLEN", "1")
    assert Settings(_env_file=None).events_maxlen == 1


def test_audit_store_default_env_and_invalid(monkeypatch):
    monkeypatch.setenv("AUDIT_STORE", "memory")
    _isolate(monkeypatch)
    assert Settings(_env_file=None).audit_store == "db"
    monkeypatch.setenv("AUDIT_STORE", "memory")
    assert Settings(_env_file=None).audit_store == "memory"
    monkeypatch.setenv("AUDIT_STORE", "file")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_as_of_reads_the_neutral_name(isolated):
    isolated.setenv("AS_OF", "2026-01-02")
    s = Settings(_env_file=None)
    assert s.as_of == date(2026, 1, 2)
    assert s.today() == date(2026, 1, 2)
    isolated.setenv("AS_OF", "")
    assert Settings(_env_file=None).as_of is None


def test_legacy_names_still_work(isolated):
    isolated.setenv("RASSED_AS_OF", "2026-03-04")
    isolated.setenv("RASSED_DATABASE_URL", "postgresql://u:p@old:5432/x")
    isolated.setenv("RASSED_REDIS_URL", "redis://old:6379/1")
    s = Settings(_env_file=None)
    assert s.as_of == date(2026, 3, 4)
    assert s.database_url == "postgresql+psycopg://u:p@old:5432/x"
    assert s.redis_url == "redis://old:6379/1"
    isolated.setenv("AS_OF", "2026-05-06")
    isolated.setenv("DATABASE_URL", "postgresql://u:p@new:5432/x")
    isolated.setenv("REDIS_URL", "redis://new:6379/2")
    s = Settings(_env_file=None)
    assert s.as_of == date(2026, 5, 6)
    assert s.database_url == "postgresql+psycopg://u:p@new:5432/x"
    assert s.redis_url == "redis://new:6379/2"


def test_legacy_names_warn(isolated):
    assert legacy_env_names({"RASSED_AS_OF": "x"}) == [("RASSED_AS_OF", "AS_OF")]
    assert legacy_env_names({"RASSED_AS_OF": "x", "AS_OF": "y"}) == []
    assert legacy_env_names({}) == []
    isolated.setenv("RASSED_AS_OF", "2026-03-04")
    get_settings.cache_clear()
    try:
        with pytest.warns(DeprecationWarning, match="AS_OF"):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_product_settings_are_namespaced(isolated):
    isolated.setenv("RASSED_TENDER_SOURCE", "json")
    s = Settings(_env_file=None)
    assert s.rassed.tender_source == "json"
    assert s.tender_source == "json"
    assert RassedSettings.model_config["env_prefix"] == "RASSED_"


def test_paths_resolve_from_repo_root(isolated):
    r = RassedSettings(data_dir="data/rassed", rules_file="data/rassed/rules/rules_draft.yaml", _env_file=None)
    assert r.rules_path == REPO_ROOT / "data/rassed/rules/rules_draft.yaml"
    assert r.rules_path.exists()  # rule catalogue is tracked in git
    assert r.clean_dir == REPO_ROOT / "data/rassed/clean"
    assert r.raw_dir == REPO_ROOT / "data/rassed/raw"
    assert Settings(as_of=date(2026, 11, 27), _env_file=None).today() == date(2026, 11, 27)


def test_shared_env_names_and_driver(isolated):
    isolated.setenv("DATABASE_URL", "postgresql://u:p@db:5432/x")
    isolated.setenv("REDIS_URL", "redis://cache:6379/1")
    isolated.setenv("AS_OF", "")
    s = Settings(_env_file=None)
    assert s.database_url == "postgresql+psycopg://u:p@db:5432/x"
    assert s.redis_url == "redis://cache:6379/1"
    assert s.as_of is None


def test_legal_store_default_env_and_invalid(monkeypatch):
    _isolate(monkeypatch)
    monkeypatch.delenv("LEGAL_STORE", raising=False)
    assert Settings(_env_file=None).legal_store == "db"
    monkeypatch.setenv("LEGAL_STORE", "memory")
    assert Settings(_env_file=None).legal_store == "memory"
    monkeypatch.setenv("LEGAL_STORE", "file")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
