"""The tracking writer is the inverse of the importer: every promise is checked by writing a workbook,
running the real importer on it and comparing. Synthetic and invented data only; no AFI data."""
import math
import zipfile
from datetime import date, datetime, time
from io import BytesIO
from pathlib import Path

import openpyxl
import pytest
from openpyxl.compat.strings import safe_string

from modules.proc_contracts.contract import TenderLot
from modules.proc_importers.adapters import tracking_xlsx as t
from modules.proc_importers.adapters.tracking_export import (
    CellTooLong, ComputedLabel, DateOutOfRange, EmptyTable, TooManyLots, TrackingExportError,
    reference_cell, write_tracking)
from modules.proc_importers.service import read_clean
from modules.proc_importers.synthetic import SYNTHETIC_AS_OF, write_dataset
from modules.proc_rules.contract import j120_milestones

AS_OF = SYNTHETIC_AS_OF
LABEL = ComputedLabel("offer_validity_j120", "contractual", "active")
DATES = ("plan_month", "tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
         "commission_submission", "board_date", "signature_date", "registration_date")
J_FIELDS = ("j60", "j90", "j120", "j120_minus_45")


# ---- helpers ------------------------------------------------------------------------------------
def at(y, m, d, hh=0, mm=0, ss=0) -> datetime:
    return datetime(y, m, d, hh, mm, ss)


def synthetic_lots(tmp_path) -> list[TenderLot]:
    write_dataset(tmp_path / "orig")
    return read_clean(tmp_path / "orig" / "clean")[0]


def lot(n, index=None, status="not_launched", **kw) -> TenderLot:
    """A hand-built lot; J values and board_after_j120 are filled consistently from the opening."""
    kw.setdefault("object", f"Objet fictif {n}")
    kw.setdefault("kind", "supplies_services")
    kw.setdefault("nature", "ordinary")
    kw.setdefault("contract_days", 90)
    kw.setdefault("reference", f"{n % 100:02d}/2026")   # the importer's own base_ref form
    if index is not None:
        kw.setdefault("lot", str(index))
    op = kw.get("opening")
    if op is not None and "j120" not in kw:
        ms = j120_milestones(op).value
        kw |= {k: datetime.combine(ms[k], op.time()) for k in J_FIELDS}
    board, j120 = kw.get("board_date"), kw.get("j120")
    kw.setdefault("board_after_j120", bool(board and j120 and board > j120))
    return TenderLot(id=f"{n}" if index is None else f"{n}.{index}", n=n, lot_index=index, status=status, **kw)


def export(lots, as_of=AS_OF):
    return write_tracking(lots, as_of, LABEL)


def reimport(content: bytes, tmp_path: Path, as_of=AS_OF) -> list[TenderLot]:
    """The importer as production runs it: main() on suivi_ao_2026.xlsx, then from_clean_rows."""
    raw, clean = tmp_path / "raw", tmp_path / "clean"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "suivi_ao_2026.xlsx").write_bytes(content)
    t.main(raw, clean, today=datetime.combine(as_of, time()))
    import json
    rows = json.loads((clean / "tenders_2026.json").read_text(encoding="utf-8"))
    return TenderLot.from_clean_rows(rows)


def round_trip(lots, tmp_path, as_of=AS_OF):
    return reimport(export(lots, as_of).content, tmp_path, as_of)


def minute(v):
    return v.replace(second=0, microsecond=0) if v is not None else None


def stripped(v):
    return v.strip() if isinstance(v, str) and v.strip() else (None if isinstance(v, str) else v)


def same_amount(a, b):
    if a is None or b is None:
        return a is b
    return (math.isnan(a) and math.isnan(b)) or a == b


def assert_round_trip(before, after):
    """R1: the fields that the plan promises, lot by lot, by id."""
    assert [x.id for x in after] == [x.id for x in before]
    for b, a in zip(before, after):
        i = b.id
        for f in ("id", "n", "lot_index", "lot", "kind", "nature", "contract_days", "status",
                  "board_after_j120"):
            assert getattr(a, f) == getattr(b, f), (i, f)
        assert a.reference == (None if not (b.reference or "").strip() else b.reference), (i, "reference")
        assert a.object == (b.object or "").strip(), (i, "object")
        for f in (*DATES, *J_FIELDS):
            assert getattr(a, f) == minute(getattr(b, f)), (i, f)
        for f in ("commission_number", "commission_opinion", "board_number", "board_opinion"):
            assert getattr(a, f) == stripped(getattr(b, f)), (i, f)
        want = t.UNSUCCESSFUL if b.status == "unsuccessful" else stripped(b.awardee)
        assert a.awardee == want, (i, "awardee")
        assert same_amount(a.amount_tnd, b.amount_tnd), (i, "amount_tnd")


def sheet(content: bytes, data_only=True):
    return openpyxl.load_workbook(BytesIO(content), data_only=data_only)[t.SHEET]


def cell_of(ws, key, row):
    return ws[f"{t.COLS[key]}{row}"]


# ---- R1 -----------------------------------------------------------------------------------------
def test_round_trip_of_the_synthetic_portfolio(tmp_path):
    before = synthetic_lots(tmp_path)
    assert len(before) == 21
    assert_round_trip(before, round_trip(before, tmp_path / "rt"))


RECORDED = ["first_lot_sent", "second_lot_opening", "corrected_sibling"]


@pytest.mark.parametrize("case", RECORDED)
def test_round_trip_after_recorded_steps(tmp_path, case):
    lots = {x.id: x for x in synthetic_lots(tmp_path)}
    none_siblings: list[tuple[str, str]] = []
    if case == "first_lot_sent":
        # tender 111 never had a send date; a step is recorded on its first lot only
        for i in ("111.1", "111.2"):
            lots[i] = lots[i].model_copy(update={"sent_for_evaluation": None})
        lots["111.1"] = lots["111.1"].model_copy(
            update={"sent_for_evaluation": at(2026, 7, 1), "status": "under_evaluation"})
        none_siblings = [("111.2", "sent_for_evaluation")]
    elif case == "second_lot_opening":
        # tender 104 has no opening anywhere; one is recorded on its second lot only
        for i in ("104.1", "104.2", "104.3"):
            lots[i] = lots[i].model_copy(update={"opening": None, **{k: None for k in J_FIELDS}})
        opening = at(2026, 10, 1)
        ms = j120_milestones(opening).value
        lots["104.2"] = lots["104.2"].model_copy(
            update={"opening": opening, **{k: datetime.combine(ms[k], time()) for k in J_FIELDS}})
        none_siblings = [("104.1", "opening"), ("104.3", "opening")]
    else:
        # a corrected opening on the second lot of tender 111, midnight, J dates from the rule
        opening = at(2026, 5, 20)
        ms = j120_milestones(opening).value
        lots["111.2"] = lots["111.2"].model_copy(
            update={"opening": opening, **{k: datetime.combine(ms[k], time()) for k in J_FIELDS}})
    before = list(lots.values())
    after = round_trip(before, tmp_path / "rt")
    assert_round_trip(before, after)
    by_id = {x.id: x for x in after}
    for lot_id, field in none_siblings:
        assert getattr(by_id[lot_id], field) is None
    if case == "corrected_sibling":
        assert by_id["111.2"].opening == at(2026, 5, 20)
        assert by_id["111.1"].opening != by_id["111.2"].opening


def boundary_lots() -> list[TenderLot]:
    ok = dict(commission_number="12", commission_opinion="avis fictif", board_number="3",
              board_opinion="avis du conseil fictif")
    return [
        lot(1),                                                    # no dates at all
        lot(2, opening=at(2026, 12, 20, 9, 30), status="published"),  # only an opening, with a time
        lot(3, opening=at(2026, 10, 1, 10), sent_for_evaluation=at(2026, 10, 5), status="under_evaluation"),
        lot(4, opening=at(2026, 9, 1, 10), sent_for_evaluation=at(2026, 9, 5),
            evaluation_report=at(2026, 12, 31, 23, 59, 59 - 59), status="evaluated"),
        lot(5, opening=at(2026, 8, 1, 10), sent_for_evaluation=at(2026, 8, 5), evaluation_report=at(2026, 8, 20),
            commission_submission=at(2026, 9, 1), status="at_commission", **ok),
        lot(6, opening=at(2026, 7, 1, 10), board_date=at(2026, 12, 31, 23, 59), commission_submission=at(2026, 8, 1),
            status="approved_waiting_signature", **ok),
        # a signed lot with the date edges: 01/01, 31/01, 29/02/2028 and a 23:59:59 input
        lot(7, plan_month=at(2026, 1, 1), tuneps_insertion=at(2026, 1, 31), opening=at(2026, 2, 3, 10),
            signature_date=at(2028, 2, 29), registration_date=at(2026, 12, 31, 23, 59, 59), status="signed",
            awardee="Entreprise fictive", amount_tnd=0.30000000000000004),
        lot(8, opening=at(2026, 3, 1, 10), awardee=None, status="unsuccessful"),   # awardee None, marker back
        lot(9, 1, opening=at(2026, 6, 1, 10), sent_for_evaluation=at(2026, 6, 5), status="under_evaluation",
            amount_tnd=1234567.89),
        lot(9, 2, opening=at(2026, 6, 1, 10), sent_for_evaluation=at(2026, 6, 5), status="under_evaluation",
            amount_tnd=0.0),
        lot(9, 3, opening=at(2026, 6, 1, 10), sent_for_evaluation=at(2026, 6, 9), status="under_evaluation",
            amount_tnd=None),
        lot(10, object=None, status="not_launched"),               # object None reads back as ""
        lot(11, commission_number="", commission_opinion="", board_number="", board_opinion="",
            opening=at(2026, 5, 1, 10), status="opened"),
        # a reference that is not of the "NN/YYYY" shape and already holds its lot label
        lot(12, 1, reference="Consultation القسط 1", opening=at(2026, 4, 1, 10), status="opened"),
        lot(12, 2, reference="Consultation القسط 2", opening=at(2026, 4, 1, 10), status="opened"),
    ]


def test_round_trip_of_boundary_lots(tmp_path):
    before = boundary_lots()
    after = round_trip(before, tmp_path)
    assert_round_trip(before, after)
    by_id = {x.id: x for x in after}
    assert by_id["4"].evaluation_report == at(2026, 12, 31, 23, 59)
    assert by_id["7"].registration_date == at(2026, 12, 31, 23, 59)   # 23:59:59 in, the minute out
    assert by_id["7"].signature_date == at(2028, 2, 29)
    assert by_id["8"].awardee == t.UNSUCCESSFUL and by_id["8"].status == "unsuccessful"
    assert by_id["10"].object == ""
    assert by_id["11"].commission_number is None and by_id["11"].board_opinion is None
    assert by_id["12.2"].reference == "Consultation القسط 2" and by_id["12.2"].lot == "2"
    assert {x.status for x in after} == {"not_launched", "published", "opened", "under_evaluation", "evaluated",
                                         "at_commission", "approved_waiting_signature", "signed", "unsuccessful"}


def test_stale_status_is_rederived_at_as_of(tmp_path):
    opening = datetime.combine(AS_OF, time())
    before = [lot(1, opening=opening, status="published"), lot(2, opening=at(2027, 3, 1), status="published")]
    after = {x.id: x for x in round_trip(before, tmp_path)}
    assert after["1"].status == "opened"
    assert after["2"].status == "published"


# ---- R3 -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("reference", [None, "", "   "])
@pytest.mark.parametrize("obj", ["Objet du lot fictif", "", "  "])
def test_reference_free_lot_rows_are_kept(tmp_path, reference, obj):
    d2, d3 = at(2026, 9, 2), at(2026, 9, 3)
    common = dict(opening=at(2026, 6, 1, 10), sent_for_evaluation=at(2026, 6, 5), status="evaluated")
    before = [
        lot(6, status="not_launched"),
        lot(7, 1, evaluation_report=at(2026, 9, 1), **common),
        lot(7, 2, reference=reference, lot=None, object=obj, evaluation_report=d2, **common),
        lot(7, 3, evaluation_report=d3, **common),
        lot(8, status="not_launched"),
    ]
    after = round_trip(before, tmp_path)
    assert len(after) == len(before)
    assert [x.id for x in after] == [x.id for x in before]
    by_id = {x.id: x for x in after}
    assert by_id["7.2"].evaluation_report == d2
    assert by_id["7.3"].evaluation_report == d3 and by_id["7.3"].reference == "07/2026"
    assert by_id["7.2"].reference is None
    ws = sheet(export(before).content)
    d_cell = [ws[f"{t.COLS['object']}{r}"].value for r in range(t.FIRST_ROW, t.FIRST_ROW + 5)][2]
    assert d_cell == (obj if obj.strip() else t.LOT_ROW)


@pytest.mark.parametrize("reference,label", [
    ("04/2026", "1"), ("04/2026", None), ("04/2026", "A-1"), ("Consultation القسط 2", "2"),
    ("ABC", "3"), ("04/2026 - القسط 2", "2"), ("  04/2026  ", "1"),
])
def test_reference_cell_inverts_the_importer(reference, label):
    cell = reference_cell(reference, label)
    assert t.lot_of(cell) == label
    if "04/2026" in reference:   # base_ref only isolates the NN/YYYY shape
        assert t.base_ref(cell) == t.base_ref(reference)
    else:
        assert cell.startswith(reference)


@pytest.mark.parametrize("reference", [None, "", "   "])
def test_reference_cell_is_none_for_a_blank_reference(reference):
    assert reference_cell(reference, "2") is None
    assert reference_cell(reference, None) is None


def test_reference_cell_leaves_a_consistent_reference_unchanged():
    assert reference_cell("04/2026 - القسط 2", "2") == "04/2026 - القسط 2"
    assert reference_cell("04/2026", None) == "04/2026"
    assert reference_cell("04/2026", "2") == "04/2026 - القسط 2"


# ---- text ---------------------------------------------------------------------------------------
def test_arabic_and_french_text_round_trip(tmp_path):
    obj = "دراسة تقنية لإنجاز مشروع ‏« Réhabilitation d'un bâtiment à Sfax » – œuvre n° 5"
    before = [lot(1, object=obj, kind="study", commission_opinion="رأي اللجنة : مقبول sous réserve",
                  board_opinion="Avis favorable ﻿é à ç", awardee="شركة المقاولات الحديثة", status="signed",
                  signature_date=at(2026, 6, 1), opening=at(2026, 3, 1, 10), amount_tnd=1500.5)]
    after = round_trip(before, tmp_path)
    assert_round_trip(before, after)
    assert after[0].object == obj and after[0].kind == "study"


FORMULAS = ["=1+1", "+216", "-5", "@SUM(A1)", '=HYPERLINK("x")', "\t=1", "\r=1"]
FREE_TEXT_KEYS = ("reference", "object", "commission_number", "commission_opinion", "board_number",
                  "board_opinion", "awardee")


def test_formula_like_text_is_never_a_formula(tmp_path):
    before = [lot(i + 1, object=v, commission_opinion=v, awardee=v, status="signed", reference=v,
                  commission_number=v, board_number=v, board_opinion=v,
                  signature_date=at(2026, 6, 1)) for i, v in enumerate(FORMULAS)]
    content = export(before).content
    wb_values = openpyxl.load_workbook(BytesIO(content), data_only=False)
    for ws in wb_values.worksheets:
        for row in ws.iter_rows():
            assert all(c.data_type != "f" for c in row)
    ws = wb_values[t.SHEET]
    for i, v in enumerate(FORMULAS):
        r = t.FIRST_ROW + i
        for key in FREE_TEXT_KEYS:
            c = cell_of(ws, key, r)
            assert c.value == v and c.data_type == "s", (v, key)
            assert c.quotePrefix is True, (v, key)
    with zipfile.ZipFile(BytesIO(content)) as z:
        for name in z.namelist():
            if name.startswith("xl/worksheets/") and name.endswith(".xml"):
                xml = z.read(name).decode("utf-8")
                assert "<f>" not in xml and "<f " not in xml
    after = reimport(content, tmp_path)
    for b, a in zip(before, after):
        want = b.object.strip()
        assert a.object == want and a.commission_opinion == want and a.awardee == want


def test_text_cells_without_a_formula_prefix_get_no_quote_prefix():
    ws = sheet(export([lot(1, object="Objet fictif")]).content, data_only=False)
    assert cell_of(ws, "object", t.FIRST_ROW).quotePrefix is not True


def test_empty_table_is_refused():
    with pytest.raises(EmptyTable) as e:
        export([])
    assert isinstance(e.value, TrackingExportError) and isinstance(e.value, ValueError)


def test_capacity_boundary(tmp_path):
    assert t.MAX_LOTS == 51
    full = [lot(i) for i in range(1, 52)]
    after = round_trip(full, tmp_path)
    assert [x.id for x in after] == [x.id for x in full]
    with pytest.raises(TooManyLots) as e:
        export([*full, lot(52)])
    assert (e.value.count, e.value.capacity) == (52, 51)
    assert "52" in str(e.value) and "Objet" not in str(e.value)


def test_text_length_boundary(tmp_path):
    ok = "x" * 32767
    assert round_trip([lot(1, object=ok, awardee=ok, status="signed", signature_date=at(2026, 6, 1))],
                      tmp_path)[0].object == ok
    for field in ("object", "awardee", "commission_opinion"):
        with pytest.raises(CellTooLong) as e:
            export([lot(1, **{field: "y" * 32768})])
        assert (e.value.lot_id, e.value.field) == ("1", field)
        assert "yyy" not in str(e.value)


def test_date_range_boundary(tmp_path):
    after = round_trip([lot(1, plan_month=at(2000, 1, 1))], tmp_path)
    assert after[0].plan_month == at(2000, 1, 1)
    with pytest.raises(DateOutOfRange) as e:
        export([lot(1, plan_month=at(1999, 12, 31, 23, 59))])
    assert (e.value.lot_id, e.value.field) == ("1", "plan_month")
    sibling = [lot(2, 1, opening=at(1999, 12, 31)), lot(2, 2, opening=at(1999, 12, 31))]
    with pytest.raises(DateOutOfRange):
        export(sibling)


def test_illegal_characters_are_removed_and_counted(tmp_path):
    before = [lot(1, object="a\x00b\x0bc", commission_opinion="ok\x1f", awardee="clean", status="signed",
                  signature_date=at(2026, 6, 1)),
              lot(2, object="propre")]
    result = export(before)
    assert result.cleaned_cells == 2
    after = reimport(result.content, tmp_path)
    assert after[0].object == "abc" and after[0].commission_opinion == "ok" and after[0].awardee == "clean"
    assert export([lot(1)]).cleaned_cells == 0


def test_non_finite_amounts_round_trip(tmp_path):
    values = [math.nan, math.inf, -math.inf]
    before = [lot(i + 1, amount_tnd=v) for i, v in enumerate(values)]
    content = export(before).content
    ws = sheet(content)
    for i, text in enumerate(("nan", "inf", "-inf")):
        c = cell_of(ws, "amount", t.FIRST_ROW + i)
        assert c.value == text and c.data_type == "s"
    after = reimport(content, tmp_path)
    assert math.isnan(after[0].amount_tnd)
    assert after[1].amount_tnd == math.inf and after[2].amount_tnd == -math.inf


AMOUNT_CASES = [0.0, 120000.0, 1234567.89, 0.3, 0.30000000000000004, 1.0000000000000002, 1e22, 1e-7,
                -42.5, 123456789012345.67]


def test_amounts_round_trip_exactly(tmp_path):
    before = [lot(i + 1, amount_tnd=x) for i, x in enumerate(AMOUNT_CASES)]
    content = export(before).content
    ws = sheet(content)
    for i, x in enumerate(AMOUNT_CASES):
        c = cell_of(ws, "amount", t.FIRST_ROW + i)
        as_number = float(safe_string(x)) == x
        assert (c.data_type == "n") == as_number, x
        if not as_number:
            assert c.value == repr(x)
    for x in (0.0, 120000.0, 1234567.89, 0.3):
        assert float(safe_string(x)) == x
    for x in (0.30000000000000004, 1.0000000000000002):
        assert float(safe_string(x)) != x
        assert cell_of(ws, "amount", t.FIRST_ROW + AMOUNT_CASES.index(x)).data_type == "s"
    after = reimport(content, tmp_path)
    assert [x.amount_tnd for x in after] == AMOUNT_CASES


def test_none_amount_is_an_empty_cell():
    ws = sheet(export([lot(1, amount_tnd=None)]).content)
    assert cell_of(ws, "amount", t.FIRST_ROW).value is None


# ---- R6, R10, structure ---------------------------------------------------------------------------
def test_computed_columns_are_values_and_labelled(tmp_path):
    lots = synthetic_lots(tmp_path)
    content = export(lots).content
    wb = openpyxl.load_workbook(BytesIO(content), data_only=False)
    ws = wb[t.SHEET]
    assert all(c.data_type != "f" for s in wb.worksheets for row in s.iter_rows() for c in row)
    for i, x in enumerate(lots):
        r = t.FIRST_ROW + i
        for key in J_FIELDS:
            assert ws[f"{t.J_COLS[key][0]}{r}"].value == minute(getattr(x, key))
    for key, (letter, header) in t.J_COLS.items():
        c = ws[f"{letter}{t.HEADER_ROW}"]
        assert c.value == header
        assert "calculée par Rassed" in c.comment.text and "offer_validity_j120" in c.comment.text
        assert "contractual" in c.comment.text and "active" in c.comment.text and c.comment.author == "Rassed"
    e_header = ws[f"{t.J_TEXT_COL}{t.HEADER_ROW}"]
    assert e_header.value == t.J_COLS["j120"][1] and e_header.comment is not None
    by_id = {x.id: x for x in lots}
    opened = lots.index(by_id["103"])
    j120 = by_id["103"].j120
    assert ws[f"{t.J_TEXT_COL}{t.FIRST_ROW + opened}"].value == f"{j120:%d/%m/%Y} / {(j120.date() - AS_OF).days} j"
    signed = lots.index(by_id["112"])
    assert ws[f"{t.J_TEXT_COL}{t.FIRST_ROW + signed}"].value is None
    legend = wb["Rassed"]
    text = " ".join(str(c.value) for row in legend.iter_rows() for c in row if c.value)
    assert "offer_validity_j120" in text and "contractual" in text and "27/11/2026" in text
    assert "21" in text and "Confidentiel" in text and "Objet fictif" not in text
    assert ws["A1"].value.startswith("Rassed") and "CONFIDENTIEL" in ws["A1"].value
    assert ws.sheet_view.rightToLeft is True


def test_no_e_header_when_no_e_cell_is_filled():
    ws = sheet(export([lot(1), lot(2, status="signed", signature_date=at(2026, 6, 1))]).content)
    assert ws[f"{t.J_TEXT_COL}{t.HEADER_ROW}"].value is None
    assert ws[f"{t.J_COLS['j120'][0]}{t.HEADER_ROW}"].value == t.J_COLS["j120"][1]


def test_workbook_properties_name_no_person():
    result = export([lot(1)])
    props = openpyxl.load_workbook(BytesIO(result.content)).properties
    assert props.creator == "Rassed" and props.lastModifiedBy is None
    assert (result.rows, result.cleaned_cells) == (1, 0)
    with zipfile.ZipFile(BytesIO(result.content)) as z:
        assert b"lastModifiedBy" not in z.read("docProps/core.xml")


def test_rows_are_packed_and_grouped_by_tender():
    lots = [lot(5, 2, row=30), lot(5, 1, row=10), lot(3, row=20), lot(9, row=None)]
    ws = sheet(export(lots).content)
    ns = [ws[f"{t.COLS['n']}{r}"].value for r in range(t.FIRST_ROW, t.FIRST_ROW + 4)]
    assert ns == [5, None, 3, 9]
