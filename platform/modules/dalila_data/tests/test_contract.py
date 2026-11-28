import pytest
from pydantic import ValidationError

from modules.dalila_data import service
from modules.dalila_data.contract import (EXPOSED_TABLES, TABLE_LEVELS, Footprint, Lot, Zone, ZoneAmenity,
                                          ZoneDocument, ZoneIndicator, ZoneService, health)
from modules.dalila_data.settings import DalilaSettings, get_dalila_settings
from modules.dalila_data.staging import MYSQL_TO_STAGING_TYPE, STAGING_LAYOUT

TYPED_TABLES = {
    "zones", "zone_outlines", "lots", "lot_holders", "lot_footprints", "zone_services", "zone_amenities",
    "zone_documents", "zone_indicators", "chatbot_logs", "chatbot_needs", "chatbot_reports", "chatbot_knowledge",
    "chatbot_sources", "import_runs", "import_issues",
}
PERSONAL_FIELDS = {"promoter", "project", "file_ref", "contract_ref", "session_id", "promoteur_id", "question",
                   "answer"}


def test_levels_and_exposure():
    assert set(TABLE_LEVELS) == TYPED_TABLES and len(TABLE_LEVELS) == 16
    personal = {t for t, level in TABLE_LEVELS.items() if level == "personal"}
    assert personal == {"lot_holders", "chatbot_logs", "chatbot_needs", "chatbot_reports", "chatbot_knowledge"}
    assert EXPOSED_TABLES <= set(TABLE_LEVELS)
    assert not EXPOSED_TABLES & personal
    for model in (Zone, Lot, Footprint, ZoneService, ZoneAmenity, ZoneDocument, ZoneIndicator):
        assert not set(model.model_fields) & PERSONAL_FIELDS, model.__name__
    with pytest.raises(TypeError):
        TABLE_LEVELS["zones"] = "public"  # type: ignore[index]


def test_source_setting(monkeypatch):
    monkeypatch.delenv("DALILA_SOURCE", raising=False)
    assert DalilaSettings(_env_file=None).source == "imported"
    with pytest.raises(ValidationError):
        DalilaSettings(source="mariadb")
    monkeypatch.setenv("DALILA_SOURCE", "mariadb")
    with pytest.raises(ValidationError):
        DalilaSettings(_env_file=None)
    monkeypatch.setenv("DALILA_SOURCE", "imported")
    assert DalilaSettings(_env_file=None).source == "imported"
    get_dalila_settings.cache_clear()
    try:
        assert service._source_name() == "imported"
    finally:
        get_dalila_settings.cache_clear()


def test_dump_path_is_absolute(monkeypatch, tmp_path):
    relative = DalilaSettings(_env_file=None, dump_file="data/dalila/afi.sql").dump_path()
    assert relative.is_absolute() and relative.parts[-3:] == ("data", "dalila", "afi.sql")
    absolute = tmp_path / "x.sql"
    assert DalilaSettings(_env_file=None, dump_file=absolute).dump_path() == absolute


def test_unknown_source_names_the_setting(monkeypatch):
    monkeypatch.setattr(service, "_source_name", lambda: "other")
    with pytest.raises(RuntimeError, match="DALILA_SOURCE"):
        service.source()


def test_staging_layout_covers_the_thirteen_tables():
    assert set(STAGING_LAYOUT) == {
        "chatbot_besoins", "chatbot_connaissances", "chatbot_logs", "chatbot_rapports", "chatbot_sources",
        "lots", "lots_kml", "zones", "zone_commodites", "zone_documents", "zone_indicateurs", "zone_kml",
        "zone_services",
    }
    for table, columns in STAGING_LAYOUT.items():
        names = [c.name for c in columns]
        assert names and len(names) == len(set(names)), table
        assert all(n == n.lower() for n in names), table
        assert all(c.pg_type in MYSQL_TO_STAGING_TYPE.values() for c in columns), table
    assert [c.name for c in STAGING_LAYOUT["lots"]][:3] == ["lot_id", "zone_id", "lot_num"]
    assert "zone_devreg" in [c.name for c in STAGING_LAYOUT["zones"]]


def test_health_down_reports_type_only(monkeypatch):
    def boom():
        raise ConnectionError("postgresql://user:secret@host/db refused")
    monkeypatch.setattr(service, "get_engine", boom)
    result = health()
    assert result.status == "down"
    assert result.details == {"error": "ConnectionError"}
    assert "secret" not in result.model_dump_json()
