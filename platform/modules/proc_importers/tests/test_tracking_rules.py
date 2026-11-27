"""Importer J-dates come from the proc_rules rule, and the comparison with AFI's J-columns.
Synthetic workbooks only; no AFI data."""
from datetime import date, datetime
from types import SimpleNamespace

import openpyxl
import pytest

from modules.proc_importers.adapters import tracking_xlsx as t

OPENING = datetime(2026, 8, 4, 9, 30)
J120_OK = datetime(2026, 12, 3)
J120_OFF = datetime(2026, 12, 2)


def build(tmp_path, rows, headers=None):
    """rows: list of dicts {n, ref, obj, opening, afi}; written from FIRST_ROW on."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = t.SHEET
    for cell, text in (headers if headers is not None else {"P7": "J120"}).items():
        ws[cell] = text
    for i, row in enumerate(rows, start=t.FIRST_ROW):
        if "n" in row:
            ws[f"B{i}"] = row["n"]
        if "ref" in row:
            ws[f"C{i}"] = row["ref"]
        if "obj" in row:
            ws[f"D{i}"] = row["obj"]
        if "opening" in row:
            ws[f"O{i}"] = row["opening"]
        if "afi" in row:
            ws[f"P{i}"] = row["afi"]
    wb.save(tmp_path / "suivi_ao_2026.xlsx")
    return tmp_path


def tender(opening=OPENING, afi=J120_OK, n=1):
    return {"n": n, "ref": f"AO {n}/2026", "obj": "x", "opening": opening, "afi": afi}


def test_importer_j_dates_equal_rule(tmp_path):
    raw = build(tmp_path, [tender()])
    rows = t.main(raw, tmp_path / "out", today=datetime(2026, 9, 1))
    assert rows[0]["j120"] == datetime(2026, 12, 3, 9, 30)
    assert rows[0]["j60"] == datetime(2026, 10, 4, 9, 30)
    assert rows[0]["j90"] == datetime(2026, 11, 3, 9, 30)
    assert rows[0]["j120_minus_45"] == datetime(2026, 10, 19, 9, 30)


def test_importer_follows_rule(tmp_path, monkeypatch):
    raw = build(tmp_path, [tender()])

    def fake(opening):
        return SimpleNamespace(value={
            "j60": date(2030, 1, 1), "j90": date(2030, 1, 2),
            "j120": date(2030, 1, 3), "j120_minus_45": date(2030, 1, 4)})

    monkeypatch.setattr(t, "j120_milestones", fake)
    rows = t.main(raw, tmp_path / "out", today=datetime(2026, 9, 1))
    assert rows[0]["j120"] == datetime(2030, 1, 3, 9, 30)
    assert rows[0]["j60"] == datetime(2030, 1, 1, 9, 30)


def test_compare_no_mismatch_when_afi_agrees(tmp_path):
    assert t.compare_with_afi_sheet(build(tmp_path, [tender()])) == []


def test_compare_flags_off_by_one(tmp_path):
    res = t.compare_with_afi_sheet(build(tmp_path, [tender(), tender(afi=J120_OFF, n=2)]))
    assert [(m["row"], m["milestone"]) for m in res] == [(t.FIRST_ROW + 1, "j120")]


def test_compare_flags_missing_afi_date(tmp_path):
    res = t.compare_with_afi_sheet(build(tmp_path, [tender(), tender(afi=None, n=2)]))
    assert len(res) == 1 and res[0]["afi"] == "empty" and res[0]["ours"] == date(2026, 12, 3)


def test_compare_flags_spreadsheet_error_cells(tmp_path):
    rows = [tender(), tender(opening="n'importe quoi", afi="#VALUE!", n=2),
            tender(afi="#VALUE!", n=3)]
    res = t.compare_with_afi_sheet(build(tmp_path, rows))
    assert [(m["row"], m["ours"], m["afi"]) for m in res] == [
        (t.FIRST_ROW + 1, "unparseable", "unparseable"),
        (t.FIRST_ROW + 2, date(2026, 12, 3), "unparseable")]


def test_compare_treats_1900_placeholder_as_empty(tmp_path):
    rows = [tender(), {"n": 2, "ref": "AO 2/2026", "obj": "x", "afi": datetime(1900, 1, 1)}]
    assert t.compare_with_afi_sheet(build(tmp_path, rows)) == []


def test_compare_survives_overflowing_opening(tmp_path):
    rows = [tender(), tender(opening=datetime(9999, 12, 1), afi=None, n=2)]
    res = t.compare_with_afi_sheet(build(tmp_path, rows))
    assert [(m["row"], m["ours"]) for m in res] == [(t.FIRST_ROW + 1, "unparseable")]


def test_compare_checks_inherited_lot_rows(tmp_path):
    lot = {"ref": "AO 1/2026 القسط 2", "afi": J120_OFF}
    res = t.compare_with_afi_sheet(build(tmp_path, [tender(), lot]))
    assert [(m["row"], m["milestone"]) for m in res] == [(t.FIRST_ROW + 1, "j120")]
    assert t.compare_with_afi_sheet(build(tmp_path, [tender(), {**lot, "afi": J120_OK}])) == []


def test_compare_flags_afi_date_without_our_opening(tmp_path):
    rows = [tender(), tender(opening="pas une date", n=2)]
    res = t.compare_with_afi_sheet(build(tmp_path, rows))
    assert [(m["row"], m["ours"]) for m in res] == [(t.FIRST_ROW + 1, "unparseable")]


def test_compare_flags_afi_date_on_skipped_row(tmp_path):
    res = t.compare_with_afi_sheet(build(tmp_path, [tender(), {"afi": J120_OK}]))
    assert [(m["row"], m["ours"]) for m in res] == [(t.FIRST_ROW + 1, "empty")]


def test_headers_distinguish_j120_and_checkpoint(tmp_path):
    wb = build(tmp_path, [tender()], headers={"P7": "J120", "R7": "J120 − 45"})
    ws = openpyxl.load_workbook(wb / "suivi_ao_2026.xlsx")[t.SHEET]
    assert t.find_afi_j_columns(ws) == {"j120": "P", "j120_minus_45": "R"}


def test_checkpoint_header_alone_is_not_j120(tmp_path):
    raw = build(tmp_path, [tender()], headers={"R7": "J120 − 45"})
    with pytest.raises(t.AfiComparisonError, match="J120 column not found"):
        t.compare_with_afi_sheet(raw)


def test_compare_rejects_ambiguous_header(tmp_path):
    raw = build(tmp_path, [tender()], headers={"P7": "J120", "R6": "J 120"})
    with pytest.raises(t.AfiComparisonError):
        t.compare_with_afi_sheet(raw)


def test_compare_refuses_vacuous_pass(tmp_path):
    raw = build(tmp_path, [{"n": 1, "ref": "AO 1/2026", "obj": "x"}])
    with pytest.raises(t.AfiComparisonError):
        t.compare_with_afi_sheet(raw)


def test_errors_do_not_leak_cell_text(tmp_path):
    raw = build(tmp_path, [tender()], headers={"P7": "J120", "R7": "J120"})
    with pytest.raises(t.AfiComparisonError) as e:
        t.compare_with_afi_sheet(raw)
    msg = str(e.value)
    assert "P" in msg and "R" in msg and "2026" not in msg and "2027" not in msg


def test_afi_failure_output_is_redacted(monkeypatch):
    def boom(raw_dir):
        raise OverflowError("date value out of range 2026-12-03")

    monkeypatch.setattr(t, "compare_with_afi_sheet", boom)
    assert t.afi_mismatch_keys("x") == (None, "comparison crashed: OverflowError")

    def known(raw_dir):
        raise t.AfiComparisonError("AFI J120 column not found")

    monkeypatch.setattr(t, "compare_with_afi_sheet", known)
    assert t.afi_mismatch_keys("x") == (None, "AFI J120 column not found")


ALL_HEADERS = {"R7": "J60", "S7": "J90", "P7": "J120", "T7": "J120 − 45"}
AFI_OURS = {"R": datetime(2026, 10, 4), "S": datetime(2026, 11, 3),
            "P": datetime(2026, 12, 3), "T": datetime(2026, 10, 19)}


def build_all_columns(tmp_path, overrides=None):
    """One tender, AFI J60/J90/J120/J120-45 columns filled with the expected dates."""
    build(tmp_path, [tender()], headers=ALL_HEADERS)
    path = tmp_path / "suivi_ao_2026.xlsx"
    wb = openpyxl.load_workbook(path)
    for letter, value in {**AFI_OURS, **(overrides or {})}.items():
        wb[t.SHEET][f"{letter}{t.FIRST_ROW}"] = value
    wb.save(path)
    return tmp_path


def test_compare_all_four_columns_agree(tmp_path):
    assert t.compare_with_afi_sheet(build_all_columns(tmp_path)) == []


@pytest.mark.parametrize("letter,milestone,afi_value", [
    ("R", "j60", datetime(2026, 10, 5)),
    ("S", "j90", datetime(2026, 11, 2)),
    ("T", "j120_minus_45", datetime(2026, 10, 20)),
])
def test_compare_checks_other_milestone_columns(tmp_path, letter, milestone, afi_value):
    res = t.compare_with_afi_sheet(build_all_columns(tmp_path, {letter: afi_value}))
    assert [(m["row"], m["milestone"]) for m in res] == [(t.FIRST_ROW, milestone)]
    assert res[0]["afi"] == afi_value.date()


def test_importer_row_without_opening_has_no_j_dates(tmp_path):
    raw = build(tmp_path, [tender(), {"n": 2, "ref": "AO 2/2026", "obj": "x"}])
    rows = t.main(raw, tmp_path / "out", today=datetime(2026, 9, 1))
    assert rows[1]["opening"] is None
    for key in ("j60", "j90", "j120", "j120_minus_45"):
        assert rows[1][key] is None
    assert rows[1]["days_left_to_j120"] is None


@pytest.mark.parametrize("header", [
    "J120-45", "J120 - 45", "J120 − 45", "J120 – 45", "J120 — 45",
    "J120–45", "j120—45"])
def test_header_accepts_dash_variants(tmp_path, header):
    wb = build(tmp_path, [tender()], headers={"P7": "J120", "R7": header})
    ws = openpyxl.load_workbook(wb / "suivi_ao_2026.xlsx")[t.SHEET]
    assert t.find_afi_j_columns(ws) == {"j120": "P", "j120_minus_45": "R"}


def test_compare_flags_numeric_afi_cell_as_unparseable(tmp_path):
    res = t.compare_with_afi_sheet(build(tmp_path, [tender(), tender(afi=46000, n=2)]))
    assert [(m["row"], m["milestone"], m["afi"]) for m in res] == [
        (t.FIRST_ROW + 1, "j120", "unparseable")]
