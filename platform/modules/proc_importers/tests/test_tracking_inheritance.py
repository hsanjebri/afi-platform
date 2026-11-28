"""The NO_DATE marker stops a lot row from inheriting its tender row's shared date; every other
cell value inherits exactly as before. Synthetic workbooks only; no AFI data."""
from datetime import datetime

import openpyxl
import pytest

from modules.proc_importers.adapters import tracking_xlsx as t

OPENING = datetime(2026, 8, 4, 9, 30)
SENT = datetime(2026, 8, 10, 8, 0)


def build(tmp_path, lot_q, lot_o=None, tender_q=SENT, extra=None):
    """A tender row (opening O, sent Q) followed by one lot row whose Q holds lot_q."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = t.SHEET
    first, second = t.FIRST_ROW, t.FIRST_ROW + 1
    ws[f"B{first}"], ws[f"C{first}"], ws[f"D{first}"] = 1, "AO 1/2026", "x"
    ws[f"O{first}"], ws[f"Q{first}"] = OPENING, tender_q
    ws[f"C{second}"] = "AO 1/2026 lot 2"
    if lot_o is not None:
        ws[f"O{second}"] = lot_o
    if lot_q is not None:
        ws[f"Q{second}"] = lot_q
    for cell, value in (extra or {}).items():
        ws[cell] = value
    path = tmp_path / "suivi_ao_2026.xlsx"
    wb.save(path)
    return openpyxl.load_workbook(path, data_only=True)[t.SHEET]


def test_no_date_marker_stops_inheritance(tmp_path):
    tender_row, lot = t._parse_rows(build(tmp_path, t.NO_DATE))
    assert tender_row["sent_for_evaluation"] == SENT
    assert lot["sent_for_evaluation"] is None
    assert lot["opening"] == OPENING


@pytest.mark.parametrize("value", [
    None, "", "   ", datetime(1900, 1, 1), "01/01/1900", "n/a", t.NO_DATE + " x",
])
def test_inheritance_is_unchanged_for_any_other_value(tmp_path, value):
    _, lot = t._parse_rows(build(tmp_path, value))
    assert lot["sent_for_evaluation"] == SENT
    assert lot["opening"] == OPENING


def test_marker_with_extra_whitespace_is_still_the_marker(tmp_path):
    spaced = "  sans   date \t/\n دون  تاريخ "
    assert t.is_no_date(spaced)
    _, lot = t._parse_rows(build(tmp_path, spaced))
    assert lot["sent_for_evaluation"] is None


def test_marker_on_a_tender_row_or_unshared_column_reads_as_no_date(tmp_path):
    ws = build(tmp_path, None, tender_q=t.NO_DATE, extra={
        f"S{t.FIRST_ROW}": t.NO_DATE, f"S{t.FIRST_ROW + 1}": t.NO_DATE})
    tender_row, lot = t._parse_rows(ws)
    assert tender_row["sent_for_evaluation"] is None
    assert tender_row["evaluation_report"] is None and lot["evaluation_report"] is None
    assert tender_row["opening"] == OPENING and lot["opening"] == OPENING
    assert lot["sent_for_evaluation"] is None
