"""export_tracking: current values, audit entry without content, nothing logged or sent, and the route.
Synthetic and invented data only; the integration tests need the throwaway PostgreSQL."""
import ast
import json
import logging
from datetime import date, datetime
from io import BytesIO
from pathlib import Path

import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from kernel.config import get_settings
from kernel.db import db_available
from kernel.events import bus
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.audit import contract as audit
from modules.identity import contract as identity
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import LifecycleEvent
from modules.proc_importers import service
from modules.proc_importers.adapters import http as export_http
from modules.proc_importers.adapters import tracking_xlsx as ts
from modules.proc_importers.contract import (
    CellTooLong, DateOutOfRange, EmptyTable, TooManyLots, TrackingExportError, export_tracking, import_afi,
    write_synthetic_dataset)
from modules.proc_rules.contract import j120_milestones

ACTION = "proc_importers.tracking_exported"
MARK_OBJECT, MARK_AWARDEE, MARK_OPINION = "MARK-OBJ-7f3a", "MARK-AWD-7f3a", "MARK-OPI-7f3a"
AMOUNT = 7654321.25


def lots_now() -> list[contracts.TenderLot]:
    return contracts.list_tenders()


def tender_row(ws, n: int) -> int:
    for r in range(ts.FIRST_ROW, ts.LAST_ROW + 1):
        if ws[f"{ts.COLS['n']}{r}"].value == n:
            return r
    raise AssertionError(f"tender {n} not in the export")


def sheet(content: bytes):
    return openpyxl.load_workbook(BytesIO(content))[ts.SHEET]


def exported_entries():
    return [e for e in audit.list_events(module="proc_importers", limit=1000) if e.action == ACTION]


@pytest.fixture
def planted(monkeypatch):
    """The synthetic lots with marker texts and an amount planted in the confidential fields."""
    lots = lots_now()
    lots[0] = lots[0].model_copy(update={"object": MARK_OBJECT, "awardee": MARK_AWARDEE,
                                         "commission_opinion": MARK_OPINION, "amount_tnd": AMOUNT})
    monkeypatch.setattr(service.contracts, "list_tenders", lambda status=None: list(lots))
    return lots


# ---- R5 ---------------------------------------------------------------------------------------
def test_export_writes_the_current_lot_values(monkeypatch):
    lots = lots_now()
    target = next(lot for lot in lots if lot.id == "105")
    changed = datetime(2026, 10, 9, 14, 30)
    lots = [lot.model_copy(update={"evaluation_report": changed}) if lot.id == "105" else lot for lot in lots]
    monkeypatch.setattr(service.contracts, "list_tenders", lambda status=None: list(lots))
    out = export_tracking("test")
    ws = sheet(out.content)
    cell = ws[f"{ts.COLS['evaluation_report']}{tender_row(ws, target.n)}"]
    assert cell.value == changed
    assert (out.rows, out.as_of) == (len(lots), get_settings().today())
    assert out.file_name == f"suivi_ao_rassed_{get_settings().today():%Y-%m-%d}.xlsx"


# ---- R10 --------------------------------------------------------------------------------------
def test_export_writes_one_content_free_audit_entry(planted):
    before = len(exported_entries())
    out = export_tracking("account-42")
    entries = exported_entries()
    assert len(entries) == before + 1
    e = entries[0]
    assert (e.actor, e.actor_kind, e.module, e.action) == ("account-42", "user", "proc_importers", ACTION)
    assert e.target == f"export:{out.as_of.isoformat()}"
    assert e.dedupe_key.startswith(f"{ACTION}:")
    assert [(s.kind, s.ref) for s in e.sources] == [("record", "proc_contracts.tender_lots")]
    assert e.details.keys() == {"as_of", "rows", "cleaned_cells"}
    assert e.details == {"as_of": out.as_of.isoformat(), "rows": len(planted), "cleaned_cells": 0}
    text = e.model_dump_json()
    for marker in (MARK_OBJECT, MARK_AWARDEE, MARK_OPINION, "7654321"):
        assert marker not in text


def test_audit_failure_returns_no_file(monkeypatch):
    def boom(event):
        raise RuntimeError("store down")
    monkeypatch.setattr(audit, "record", boom)
    with pytest.raises(audit.AuditWriteFailed):
        export_tracking("test")


# ---- R8 ---------------------------------------------------------------------------------------
def test_export_logs_no_content(planted, caplog):
    caplog.set_level(logging.DEBUG)
    caplog.set_level(logging.DEBUG, logger="openpyxl")
    export_tracking("test")
    text = caplog.text + " ".join(r.getMessage() for r in caplog.records)
    for marker in (MARK_OBJECT, MARK_AWARDEE, MARK_OPINION, "7654321"):
        assert marker not in text


def test_errors_carry_no_cell_content(monkeypatch):
    base = lots_now()
    marker = "MARK-ERR-91c2"
    cases = [
        [],
        base * 3,
        [base[0].model_copy(update={"object": marker + "x" * 32767})],
        [base[0].model_copy(update={"object": marker, "opening": datetime(1999, 12, 31, 10)})],
    ]
    for lots in cases:
        monkeypatch.setattr(service.contracts, "list_tenders", lambda status=None, lots=lots: list(lots))
        with pytest.raises(TrackingExportError) as err:
            export_tracking("test")
        assert marker not in str(err.value)
        assert marker not in repr(err.value.args)
    kinds = []
    for lots in cases:
        monkeypatch.setattr(service.contracts, "list_tenders", lambda status=None, lots=lots: list(lots))
        with pytest.raises(TrackingExportError) as err:
            export_tracking("test")
        kinds.append(type(err.value))
    assert kinds == [EmptyTable, TooManyLots, CellTooLong, DateOutOfRange]


# ---- R9 ---------------------------------------------------------------------------------------
def test_export_sends_nothing(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("an export must publish no event")
    monkeypatch.setattr(bus, "publish", boom)
    assert export_tracking("test").rows > 0


FORBIDDEN = ("modules.inference", "modules.guards", "httpx", "requests", "smtplib", "socket", "urllib",
             "telegram")


def _imported_names(tree: ast.AST) -> list[str]:
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names.append(node.module or "")
            names += [f"{node.module}.{a.name}" for a in node.names]
    return names


def test_export_code_imports_no_sender():
    base = Path(service.__file__).parent
    trees = {
        "tracking_export": ast.parse((base / "adapters" / "tracking_export.py").read_text(encoding="utf-8")),
        "http": ast.parse((base / "adapters" / "http.py").read_text(encoding="utf-8")),
    }
    module = ast.parse(Path(service.__file__).read_text(encoding="utf-8"))
    trees["service"] = ast.Module(body=[n for n in module.body if isinstance(n, (ast.Import, ast.ImportFrom))],
                                  type_ignores=[])
    for label, tree in trees.items():
        for name in _imported_names(tree):
            assert not any(name == f or name.startswith(f + ".") for f in FORBIDDEN), (label, name)
            assert "notify" not in name.lower(), (label, name)


# ---- the route (own small app; mounting and roles belong to the app) ---------------------------
def _client(user_id="u-1") -> TestClient:
    app = FastAPI()
    app.include_router(export_http.router)
    app.dependency_overrides[identity.current_user] = lambda: identity.User(
        id=user_id, display_name="Test", email="t@example.test", roles=["procurement_officer"])
    return TestClient(app)


def test_route_serves_the_workbook_with_no_store():
    r = _client().get("/exports/tracking")
    assert r.status_code == 200
    assert r.headers["content-type"] == export_http.XLSX
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"].startswith('attachment; filename="suivi_ao_rassed_')
    assert sheet(r.content)[f"{ts.COLS['n']}{ts.FIRST_ROW}"].value is not None


def test_route_maps_refusals_to_409(monkeypatch):
    monkeypatch.setattr(service.contracts, "list_tenders", lambda status=None: [])
    r = _client().get("/exports/tracking")
    assert r.status_code == 409
    assert r.json()["detail"] == str(EmptyTable())


def test_route_audit_failure_returns_no_file(monkeypatch):
    def boom(event):
        raise RuntimeError("store down")
    monkeypatch.setattr(audit, "record", boom)
    with pytest.raises(audit.AuditWriteFailed):
        _client().get("/exports/tracking")


# ---- integration: current state through the real database --------------------------------------
@pytest.fixture
def db_dataset(tmp_path, monkeypatch):
    """A database imported from a synthetic workbook edited so that tender 111 has no send date and the
    second lot of tender 104 has a whitespace-only reference."""
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    from kernel.migrations import upgrade
    write_synthetic_dataset(tmp_path)
    raw = tmp_path / "raw" / "suivi_ao_2026.xlsx"
    wb = openpyxl.load_workbook(raw)
    ws = wb[ts.SHEET]
    ws[f"{ts.COLS['sent_for_evaluation']}{tender_row(ws, 111)}"].value = None
    ws[f"{ts.COLS['reference']}{tender_row(ws, 104) + 1}"].value = "   "
    wb.save(raw)
    monkeypatch.setenv("RASSED_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RASSED_TENDER_SOURCE", "db")
    try:
        with temporary_database() as url:
            upgrade(engine=guarded_engine(url))
            with configured_database(url):
                import_afi(from_raw=True)
                yield tmp_path
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def _event(lot_id, step, on, correction=False):
    return LifecycleEvent(lot_id=lot_id, step=step, on=on, recorded_by="test", confirmed=True,
                          correction=correction, note="correction de test" if correction else None)


@pytest.mark.integration
def test_recorded_steps_reach_the_export(db_dataset, tmp_path):
    d1, d2 = date(2026, 7, 1), date(2026, 7, 2)
    contracts.record_event(_event("111.1", "sent_for_evaluation", d1))
    contracts.record_event(_event("111.1", "sent_for_evaluation", d2, correction=True))
    out = export_tracking("test")
    ws = sheet(out.content)
    q = ts.COLS["sent_for_evaluation"]
    r = tender_row(ws, 111)
    assert ws[f"{q}{r}"].value.date() == d2
    assert ws[f"{q}{r + 1}"].value == ts.NO_DATE

    scratch = tmp_path / "scratch"
    (scratch / "raw").mkdir(parents=True)
    (scratch / "raw" / "suivi_ao_2026.xlsx").write_bytes(out.content)
    (scratch / "clean").mkdir()
    ts.main(scratch / "raw", scratch / "clean", today=datetime.combine(out.as_of, datetime.min.time()))
    clean = json.loads((scratch / "clean" / "tenders_2026.json").read_text(encoding="utf-8"))
    rows = {lot.id: lot for lot in contracts.TenderLot.from_clean_rows(clean)}
    assert rows["111.2"].sent_for_evaluation is None
    assert rows["111.1"].sent_for_evaluation.date() == d2


@pytest.mark.integration
def test_j120_follows_a_recorded_opening(db_dataset):
    new_opening = date(2026, 11, 25)
    contracts.record_event(_event("102", "opening", new_opening, correction=True))
    ws = sheet(export_tracking("test").content)
    cell = ws[f"{ts.J_COLS['j120'][0]}{tender_row(ws, 102)}"]
    assert cell.value.date() == j120_milestones(new_opening).value["j120"]


@pytest.mark.integration
def test_confirmed_step_stays_on_its_lot_after_round_trip(db_dataset):
    by_id = {lot.id: lot for lot in contracts.list_tenders()}
    assert by_id["104.2"].reference in ("", None)
    assert by_id["104.3"].evaluation_report is not None and by_id["104.2"].evaluation_report is None
    s2, s3 = date(2026, 11, 20), date(2026, 11, 21)
    contracts.record_event(_event("104.2", "signature_date", s2))
    contracts.record_event(_event("104.3", "signature_date", s3))
    count = len(by_id)

    out = export_tracking("test")
    (db_dataset / "raw" / "suivi_ao_2026.xlsx").write_bytes(out.content)
    report = import_afi(from_raw=True)
    assert report.orphan_events == [] and report.conflicts == []
    after = {lot.id: lot for lot in contracts.list_tenders()}
    assert len(after) == count
    assert after["104.2"].signature_date.date() == s2 and after["104.2"].evaluation_report is None
    assert after["104.3"].signature_date.date() == s3
    assert after["104.3"].evaluation_report == by_id["104.3"].evaluation_report
    assert after["104.2"].reference is None


# ---- label wiring -----------------------------------------------------------------------------
def test_export_label_comes_from_the_j120_rule():
    rule = j120_milestones(get_settings().today())
    out = export_tracking("test")
    wb = openpyxl.load_workbook(BytesIO(out.content))
    wanted = f"règle {rule.rule_id}, {rule.kind}, {rule.status}"
    legend = " ".join(str(c.value) for row in wb["Rassed"].iter_rows() for c in row if c.value)
    assert legend.count(wanted) >= len(ts.J_COLS)
    ws = wb[ts.SHEET]
    for letter, _ in ts.J_COLS.values():
        assert wanted in ws[f"{letter}{ts.HEADER_ROW}"].comment.text
