import subprocess
import sys
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from modules.audit.contract import requires_validation
from modules.dalila_activities import contract, service
from modules.dalila_activities.contract import (
    ACTION_CONFIRMATION_ABANDONED, ACTION_ROW_ADDED, ACTION_ROW_EDITED, ACTION_ROW_REJECTED, ACTION_ZONE_CONFIRMED,
    NEIGHBOUR_LABELS, QUOTE_MAX, QUOTE_MIN, STATUS_LABELS, ActivityRow, AdjacencyFinding, Citation, NewRow,
    ProposedRow,
)
from modules.dalila_activities.settings import DalilaActivitiesSettings, get_settings

NOW = datetime(2026, 1, 1, tzinfo=UTC)
QUOTE = "Les activités de transformation sont interdites."


def _new(**over):
    base = dict(zone_code=1, kind="activity", activity_id="agro_food", status="forbidden",
                document_id=1, page=1, quote=QUOTE)
    base.update(over)
    return NewRow(**base)


def _row(**over):
    base = dict(id=1, zone_code=1, kind="activity", activity_id="agro_food", status="forbidden", document_id=1,
                page=1, quote=QUOTE, proposed_by="pattern", state="pending", version=1, created_at=NOW,
                updated_at=NOW)
    base.update(over)
    return ActivityRow(**base)


def _proposed(**over):
    base = dict(kind="activity", activity_id="agro_food", status="forbidden", page=1, quote=QUOTE)
    base.update(over)
    return ProposedRow(**base)


ROW_MAKERS = [_new, _row, _proposed]


@pytest.mark.parametrize("make", ROW_MAKERS)
def test_conditional_requires_a_condition(make):
    with pytest.raises(ValidationError):
        make(status="conditional")
    with pytest.raises(ValidationError):
        make(status="conditional", condition="   ")
    assert make(status="conditional", condition="à plus de 50 m").condition == "à plus de 50 m"


@pytest.mark.parametrize("make", ROW_MAKERS)
def test_condition_only_when_conditional(make):
    with pytest.raises(ValidationError):
        make(status="forbidden", condition="à plus de 50 m")
    with pytest.raises(ValidationError):
        make(status="allowed", condition="à plus de 50 m")


@pytest.mark.parametrize("make", ROW_MAKERS)
def test_activity_row_has_no_partner(make):
    with pytest.raises(ValidationError):
        make(kind="activity", other_activity_id="chemical")
    assert make(kind="adjacency", other_activity_id="chemical").other_activity_id == "chemical"
    assert make(kind="adjacency").other_activity_id is None


@pytest.mark.parametrize("make", ROW_MAKERS)
def test_adjacency_cannot_be_allowed(make):
    with pytest.raises(ValidationError):
        make(kind="adjacency", status="allowed", other_activity_id="chemical")
    assert make(kind="adjacency", status="forbidden", other_activity_id="chemical")


@pytest.mark.parametrize("make", ROW_MAKERS)
def test_quote_length_bounds(make):
    assert (QUOTE_MIN, QUOTE_MAX) == (10, 1000)
    for bad in ("x" * 9, "x" * 1001, " " * 20 + "x" * 9 + " " * 20):
        with pytest.raises(ValidationError):
            make(quote=bad)
    for good in ("x" * 10, "x" * 1000, "  " + "x" * 10 + "  "):
        assert make(quote=good)


def test_rows_refuse_unknown_fields_and_are_frozen():
    with pytest.raises(ValidationError):
        _new(surprise=1)
    with pytest.raises(ValidationError):
        _row().page = 2


def test_row_defaults_carry_the_draft_label_and_rule_kind():
    row = _row()
    assert row.label == "à valider" and row.rule_kind == "contractual"
    assert contract.DRAFT_LABEL_AR == "في انتظار المصادقة"


def test_importing_the_contract_does_not_import_the_service():
    code = ("import sys; import modules.dalila_activities.contract; "
            "assert 'modules.dalila_activities.service' not in sys.modules")
    subprocess.run([sys.executable, "-c", code], check=True, timeout=120)


def test_settings_prefix_and_defaults(monkeypatch):
    for name in ("STORE", "DOCUMENTS_DIR", "CONFIG_FILE", "MAX_PDF_BYTES", "MAX_PDF_PAGES", "MAX_TEXT_CHARS",
                 "EXTRACT_TIMEOUT_S", "PDF_MEMORY_MB", "MIN_PAGE_CHARS", "OCR_ENGINE"):
        monkeypatch.delenv(f"DALILA_ACTIVITIES_{name}", raising=False)
    s = DalilaActivitiesSettings(_env_file=None)
    assert (s.store, s.documents_dir, s.config_file) == ("db", None, None)
    assert (s.max_pdf_bytes, s.max_pdf_pages, s.max_text_chars) == (25 * 2**20, 300, 1_000_000)
    assert (s.extract_timeout_s, s.pdf_memory_mb, s.min_page_chars, s.ocr_engine) == (60, 1024, 20, "none")
    assert s.config_path().name == "activities.yaml" and s.config_path().parent.name == "config"
    assert s.documents_path() is None
    monkeypatch.setenv("DALILA_ACTIVITIES_MAX_PDF_PAGES", "7")
    assert DalilaActivitiesSettings(_env_file=None).max_pdf_pages == 7
    get_settings.cache_clear()
    assert get_settings().max_pdf_pages == 7


def test_settings_blank_means_default(monkeypatch):
    for name in ("STORE", "MAX_PDF_PAGES", "EXTRACT_TIMEOUT_S", "DOCUMENTS_DIR", "CONFIG_FILE"):
        monkeypatch.setenv(f"DALILA_ACTIVITIES_{name}", "")
    s = DalilaActivitiesSettings(_env_file=None)
    assert (s.store, s.max_pdf_pages, s.extract_timeout_s) == ("db", 300, 60)
    assert s.documents_dir is None and s.config_file is None


@pytest.mark.parametrize("name,value", [
    ("MAX_PDF_BYTES", "0"), ("MAX_PDF_PAGES", "-1"), ("MAX_TEXT_CHARS", "0"), ("EXTRACT_TIMEOUT_S", "0"),
    ("PDF_MEMORY_MB", "0"), ("MIN_PAGE_CHARS", "0"), ("STORE", "elsewhere"), ("OCR_ENGINE", "tesseract"),
])
def test_settings_refuse_unsafe_values(monkeypatch, name, value):
    monkeypatch.setenv(f"DALILA_ACTIVITIES_{name}", value)
    with pytest.raises(ValidationError):
        DalilaActivitiesSettings(_env_file=None)


def test_relative_paths_resolve_against_the_repository_root(monkeypatch, tmp_path):
    from kernel.config import REPO_ROOT
    monkeypatch.setenv("DALILA_ACTIVITIES_DOCUMENTS_DIR", "some/folder")
    monkeypatch.setenv("DALILA_ACTIVITIES_CONFIG_FILE", "some/file.yaml")
    s = DalilaActivitiesSettings(_env_file=None)
    assert s.documents_path() == REPO_ROOT / "some/folder"
    assert s.config_path() == REPO_ROOT / "some/file.yaml"
    monkeypatch.setenv("DALILA_ACTIVITIES_DOCUMENTS_DIR", str(tmp_path))
    assert DalilaActivitiesSettings(_env_file=None).documents_path() == tmp_path


def test_labels_have_french_and_arabic():
    assert set(STATUS_LABELS) == {"allowed", "forbidden", "conditional", "unknown", "not_confirmed"}
    assert set(NEIGHBOUR_LABELS) == {"compatible", "incompatible", "undetermined", "no_rule"}
    for table in (STATUS_LABELS, NEIGHBOUR_LABELS):
        for labels in table.values():
            assert set(labels) == {"fr", "ar"} and all(labels.values())
    assert STATUS_LABELS["forbidden"] == {"fr": "interdite", "ar": "ممنوعة"}
    assert NEIGHBOUR_LABELS["no_rule"] == {"fr": "aucune règle", "ar": "لا توجد قاعدة"}


def test_table_levels():
    assert {k for k, v in contract.TABLE_LEVELS.items() if v == "public"} == {
        "documents", "pages", "activity_rows", "confirmed_rows"}
    assert {k for k, v in contract.TABLE_LEVELS.items() if v == "internal"} == {"confirmations", "zone_locks"}


def _finding(**over):
    base = dict(row_id=1, citation=Citation(zone_document_id=1, document_id=1, file_name="a.pdf", sha256="0" * 64,
                                           page=1, quote=QUOTE), outcome="breach")
    base.update(over)
    return AdjacencyFinding(**base)


def test_finding_why_only_when_not_evaluable():
    assert _finding(outcome="breach").why is None
    assert _finding(outcome="clear").why is None
    assert _finding(outcome="not_evaluable", why="no_partner").why == "no_partner"
    for bad in (dict(outcome="not_evaluable"), dict(outcome="breach", why="no_partner"),
                dict(outcome="clear", why="conditional_rule")):
        with pytest.raises(ValidationError):
            _finding(**bad)


def test_confirmation_action_requires_validation_in_audit():
    assert ACTION_ZONE_CONFIRMED == "dalila_activities.zone_table.confirmed"
    assert requires_validation(ACTION_ZONE_CONFIRMED)
    for action in (ACTION_ROW_ADDED, ACTION_ROW_EDITED, ACTION_ROW_REJECTED, ACTION_CONFIRMATION_ABANDONED):
        assert not requires_validation(action)


@pytest.mark.parametrize("fn", [contract.check_activity, lambda z, a: contract.check_neighbours(z, 1, a)])
def test_activity_query_is_validated_before_anything_runs(fn, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("service reached")
    monkeypatch.setattr(service, "check_activity", boom)
    monkeypatch.setattr(service, "check_neighbours", boom)
    for bad in ("", "   ", "x" * 201, "  " + "x" * 201):
        with pytest.raises(ValueError):
            fn(1, bad)
    with pytest.raises(AssertionError):  # 200 characters pass validation and reach the service
        fn(1, "x" * 200)
    with pytest.raises(AssertionError):
        fn(1, "  " + "x" * 200 + "  ")


def test_query_is_trimmed_before_delegation(monkeypatch):
    seen = []
    monkeypatch.setattr(service, "check_activity", lambda z, a: seen.append(a))
    contract.check_activity(1, "  logistique  ")
    assert seen == ["logistique"]


def test_errors_carry_a_reason_and_share_a_base():
    for exc in (contract.ReviewRefused, contract.ExtractionRefused):
        assert exc("why").reason == "why" and issubclass(exc, contract.ActivitiesError)
    for exc in (contract.ZoneNotFound, contract.RowNotFound, contract.DocumentNotFound):
        assert issubclass(exc, contract.ActivitiesError)
