"""The writer holds no layout of its own: it follows tracking_xlsx at call time. Synthetic data only."""
from datetime import datetime
from io import BytesIO

import openpyxl
import pytest

from modules.proc_contracts.contract import TenderLot
from modules.proc_importers import synthetic
from modules.proc_importers.adapters import tracking_xlsx as t
from modules.proc_importers.adapters.tracking_export import ComputedLabel, write_tracking
from modules.proc_importers.service import read_clean

LABEL = ComputedLabel("offer_validity_j120", "contractual", "active")


@pytest.fixture()
def lots(tmp_path):
    synthetic.write_dataset(tmp_path)
    return read_clean(tmp_path / "clean")[0]


def export_sheet(lots, sheet_name=None):
    content = write_tracking(lots, synthetic.SYNTHETIC_AS_OF, LABEL).content
    wb = openpyxl.load_workbook(BytesIO(content), data_only=True)
    return wb[sheet_name or t.SHEET]


def test_every_importer_column_is_written_at_its_letter(lots):
    ws = export_sheet(lots)
    full = next(x for x in lots if x.id == "115")   # signed, with every value the importer reads
    row = t.FIRST_ROW + lots.index(full)
    assert ws[f"{t.COLS['n']}{row}"].value == 115
    assert ws[f"{t.COLS['object']}{row}"].value == full.object
    assert ws[f"{t.COLS['awardee']}{row}"].value == full.awardee
    assert ws[f"{t.COLS['opening']}{row}"].value == full.opening
    assert ws[f"{t.COLS['signature_date']}{row}"].value == full.signature_date
    for key, letter in t.COLS.items():
        assert ws[f"{letter}{t.HEADER_ROW}"].value == t.HEADERS[key], key
    for key, (letter, header) in t.J_COLS.items():
        assert ws[f"{letter}{t.HEADER_ROW}"].value == header
        assert ws[f"{letter}{row}"].value == getattr(full, key)


def test_writer_follows_a_moved_column(monkeypatch):
    monkeypatch.setattr(t, "COLS", {**t.COLS, "object": "H"})
    lot = TenderLot(id="1", n=1, object="Objet fictif", status="not_launched")
    ws = export_sheet([lot])
    assert ws[f"H{t.FIRST_ROW}"].value == "Objet fictif"
    assert ws[f"D{t.FIRST_ROW}"].value is None
    assert ws[f"H{t.HEADER_ROW}"].value == t.HEADERS["object"]
    assert ws[f"D{t.HEADER_ROW}"].value is None


def test_sheet_name_and_rows_come_from_the_importer(monkeypatch, tmp_path):
    monkeypatch.setattr(t, "SHEET", "feuille fictive")
    monkeypatch.setattr(t, "FIRST_ROW", 10)
    monkeypatch.setattr(t, "LAST_ROW", 12)
    monkeypatch.setattr(t, "MAX_LOTS", 3)
    monkeypatch.setattr(t, "HEADER_ROW", 9)
    lots = [TenderLot(id=str(i), n=i, object=f"Objet fictif {i}", status="not_launched") for i in (1, 2, 3)]
    content = write_tracking(lots, synthetic.SYNTHETIC_AS_OF, LABEL).content
    wb = openpyxl.load_workbook(BytesIO(content), data_only=True)
    assert wb.sheetnames[0] == "feuille fictive"
    ws = wb["feuille fictive"]
    assert [ws[f"B{r}"].value for r in (10, 11, 12)] == [1, 2, 3]
    assert ws["B13"].value is None and ws["B8"].value is None
    assert ws[f"D9"].value == t.HEADERS["object"]
    # and the real importer, patched the same way, reads it back
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "suivi_ao_2026.xlsx").write_bytes(content)
    assert [r["n"] for r in t.main(raw, tmp_path / "clean", today=datetime(2026, 11, 27))] == [1, 2, 3]


def test_headers_cover_exactly_the_importer_columns():
    assert t.HEADERS.keys() == t.COLS.keys()
    assert all(isinstance(v, str) and v.strip() for v in t.HEADERS.values())


def test_find_afi_j_columns_reads_the_export(lots):
    expected = {key: letter for key, (letter, _) in t.J_COLS.items()}
    assert t.find_afi_j_columns(export_sheet(lots)) == expected
    # no lot has an opening: no J cell and no column E header, and the lookup does not raise
    no_opening = [x.model_copy(update={"opening": None, "j60": None, "j90": None, "j120": None,
                                       "j120_minus_45": None}) for x in lots]
    ws = export_sheet(no_opening)
    assert t.find_afi_j_columns(ws) == expected


def test_synthetic_writer_agrees_with_the_importer_map():
    assert synthetic.COLUMNS.items() <= t.COLS.items()
    assert {letter: header for letter, (header, _) in synthetic.J_COLUMNS.items()} == \
        {letter: header for letter, header in t.J_COLS.values()}
    assert synthetic.J_TEXT_COLUMN == t.J_TEXT_COL


def test_writer_follows_moved_j_columns(monkeypatch):
    monkeypatch.setattr(t, "J_COLS", {**t.J_COLS, "j90": ("AC", "J90")})
    monkeypatch.setattr(t, "J_TEXT_COL", "AD")
    opening = datetime(2026, 3, 2, 10, 0)
    lot = TenderLot(id="1", n=1, object="Objet fictif", status="opened", opening=opening,
                    j60=datetime(2026, 5, 1, 10), j90=datetime(2026, 5, 31, 10),
                    j120=datetime(2026, 6, 30, 10), j120_minus_45=datetime(2026, 5, 16, 10))
    ws = export_sheet([lot])
    r = t.FIRST_ROW
    assert ws[f"AC{r}"].value == lot.j90 and ws[f"AC{t.HEADER_ROW}"].value == "J90"
    assert ws[f"X{r}"].value is None and ws[f"X{t.HEADER_ROW}"].value is None
    assert ws[f"AD{r}"].value.startswith("30/06/2026 / ")
    assert ws[f"AD{t.HEADER_ROW}"].value == t.J_COLS["j120"][1]
    assert ws[f"AD{t.HEADER_ROW}"].comment is not None
    assert ws[f"E{r}"].value is None and ws[f"E{t.HEADER_ROW}"].value != t.J_COLS["j120"][1]
