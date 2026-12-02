"""The importer's Director General flag follows the internal rule (#62). Synthetic workbook, fictitious note."""
from datetime import date, datetime, timedelta

import openpyxl

from modules.proc_importers.adapters import tracking_xlsx as t
from modules.proc_legal import contract as legal
from modules.proc_rules import contract as rules

NOTE = "afi-dg-evaluation-note"
SENT = datetime(2026, 3, 2)
TODAY = datetime(2026, 9, 1)


def workbook(tmp_path, days_list):
    """One tender per entry; its evaluation report is `days` after it was sent for evaluation (None: not reported)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = t.SHEET
    ws["P7"] = "J120"
    for i, days in enumerate(days_list, start=t.FIRST_ROW):
        ws[f"B{i}"], ws[f"C{i}"], ws[f"D{i}"] = i, f"AO {i}/2026", "x"
        ws[f"O{i}"] = datetime(2026, 1, 5, 9, 30)
        ws[f"Q{i}"] = SENT
        if days is not None:
            ws[f"S{i}"] = SENT + timedelta(days=days)
    wb.save(tmp_path / "suivi_ao_2026.xlsx")
    return tmp_path


def flags(tmp_path, days_list):
    rows = t.main(workbook(tmp_path, days_list), tmp_path / "out", today=TODAY)
    return [(r["evaluation_days"], r["dg_authorization_needed"]) for r in rows]


def validate_dg_rule():
    legal.add_internal_note(NOTE, "Note fictive de la DG (invente)", "legal.admin")
    legal.receive_internal_note(NOTE, date(2020, 1, 1), legal.hash_note_text("Texte fictif (invente)."), "legal.admin")
    rule = "dg_authorization_if_late_evaluation"
    rules.validate_internal_rule(rule, "Amel Ben Salah", "legal_admin", rules.citation_state(rule).fingerprint, NOTE,
                                 "Note fictive relue (invente)")


def test_flag_is_absent_while_the_rule_is_inactive(tmp_path):
    assert flags(tmp_path, [1, 15, 16, 60]) == [(1, None), (15, None), (16, None), (60, None)]


def test_flag_boundary_once_the_rule_is_validated(tmp_path):
    validate_dg_rule()
    assert flags(tmp_path, [14, 15, 16, 17]) == [(14, False), (15, False), (16, True), (17, True)]


def test_a_tender_without_evaluation_dates_has_no_flag_either_way(tmp_path):
    validate_dg_rule()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = t.SHEET
    ws["P7"] = "J120"
    ws["B8"], ws["C8"], ws["D8"], ws["O8"] = 1, "AO 1/2026", "x", datetime(2026, 1, 5, 9, 30)
    wb.save(tmp_path / "suivi_ao_2026.xlsx")
    (row,) = t.main(tmp_path, tmp_path / "out", today=TODAY)
    assert row["evaluation_days"] is None and row["dg_authorization_needed"] is None
