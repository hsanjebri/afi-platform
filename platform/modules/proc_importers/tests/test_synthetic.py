"""The synthetic AFI-shaped data set: the real importers read it, and it is invented and labelled so.
Expected values come from the portfolio table of the specification, not from a run."""
import json
from pathlib import Path
from datetime import date, datetime

import openpyxl
import pytest

from kernel.config import resolve
from modules.proc_importers import contract
from modules.proc_importers.adapters import tracking_xlsx
from modules.proc_importers.service import read_clean
from modules.proc_importers.synthetic import SYNTHETIC_AS_OF, write_dataset

EXPECTED_STATUS = {
    "101": "not_launched", "102": "published", "103": "opened",
    "104.1": "under_evaluation", "104.2": "under_evaluation", "104.3": "evaluated",
    "105": "at_commission", "106": "approved_waiting_signature", "107": "evaluated",
    "108": "under_evaluation", "109": "at_commission", "110": "approved_waiting_signature",
    "111.1": "under_evaluation", "111.2": "evaluated", "112": "signed", "113": "unsuccessful",
    "114": "at_commission", "115": "signed", "116": "signed",
    "117": "approved_waiting_signature", "118": "evaluated",
}


@pytest.fixture()
def dataset(tmp_path):
    counts = write_dataset(tmp_path)
    return tmp_path, counts


def lots_by_id(data_dir):
    lots, _ = read_clean(data_dir / "clean")
    return {lot.id: lot for lot in lots}


def test_generated_set_has_the_specified_portfolio(dataset):
    data_dir, counts = dataset
    lots = lots_by_id(data_dir)
    assert counts == (21, 11)
    assert {i: lot.status for i, lot in lots.items()} == EXPECTED_STATUS
    assert [i for i in lots if lots[i].n == 104] == ["104.1", "104.2", "104.3"]
    assert lots["106"].lot_index is None
    assert lots["106"].opening == datetime(2026, 8, 3, 10, 0)
    assert lots["106"].j120 == datetime(2026, 12, 2, 10, 0)


def test_statuses_agree_with_the_table(dataset):
    """Statuses as written in the clean JSON rows (row order), against the table of the specification."""
    data_dir, _ = dataset
    rows = json.loads((data_dir / "clean" / "tenders_2026.json").read_text(encoding="utf-8"))
    assert [r["status"] for r in rows] == list(EXPECTED_STATUS.values())
    assert all(r["days_left_to_j120"] is None or r["status"] not in ("signed", "unsuccessful") for r in rows)


def test_placeholders_and_amounts(dataset):
    data_dir, _ = dataset
    lots = lots_by_id(data_dir)
    assert lots["103"].sent_for_evaluation is None  # 1900-01-01 placeholder
    assert lots["102"].tuneps_insertion == datetime(2026, 11, 17)  # written as DD/MM/YYYY text
    assert lots["115"].amount_tnd == 85500.5
    assert lots["113"].amount_tnd is None
    assert lots["113"].status == "unsuccessful"
    assert lots["113"].commission_submission == datetime(2026, 8, 19)  # as_of - 100


def test_plan_rows(dataset):
    data_dir, _ = dataset
    plan = json.loads((data_dir / "clean" / "plan_2026.json").read_text(encoding="utf-8"))
    assert len(plan["tenders"]) == 8  # the total row is ignored
    assert len(plan["consultations"]) == 3
    assert plan["tenders"][0]["planned"]["purchasing_commission"] is None
    assert plan["tenders"][0]["planned"]["prepare_specifications"] == "2026-02"
    assert plan["consultations"][0]["planned"]["open_offers"] is None
    assert plan["consultations"][0]["planned"]["prepare_specifications"] == "2026-05"


def test_sheet_j_columns_match_our_rule(dataset):
    data_dir, _ = dataset
    assert tracking_xlsx.afi_mismatch_keys(data_dir / "raw") == ([], None)


def test_j_columns_follow_the_real_layout(dataset):
    data_dir, _ = dataset
    ws = openpyxl.load_workbook(data_dir / "raw" / "suivi_ao_2026.xlsx")[tracking_xlsx.SHEET]
    assert tracking_xlsx.find_afi_j_columns(ws) == {"j60": "W", "j90": "X", "j120": "Y", "j120_minus_45": "Z"}
    assert ws["E7"].value == ws["Y7"].value
    assert isinstance(ws["E11"].value, str) and ws["E11"].value.endswith(" j")  # text, never a date cell
    assert isinstance(ws["Y11"].value, datetime)
    assert all(ws[f"{c}{r}"].value is None for r in range(8, 29) for c in "PRTU")
    # lot rows 104.2 and 104.3 (rows 12, 13) leave E and W to Z blank
    assert all(ws[f"{c}{r}"].value is None for r in (12, 13) for c in "EWXYZ")


def test_generation_is_deterministic(tmp_path):
    write_dataset(tmp_path / "a")
    write_dataset(tmp_path / "b")
    for name in ("tenders_2026.json", "plan_2026.json"):
        assert (tmp_path / "a" / "clean" / name).read_text(encoding="utf-8") == \
               (tmp_path / "b" / "clean" / name).read_text(encoding="utf-8")


def test_labelled_synthetic(dataset):
    data_dir, _ = dataset
    assert "aucune donnée AFI" in (data_dir / "SYNTHETIC.md").read_text(encoding="utf-8")
    for name in ("suivi_ao_2026.xlsx", "plan_previsionnel_2026.xlsx"):
        wb = openpyxl.load_workbook(data_dir / "raw" / name)
        assert "SYNTHETIC" in wb.sheetnames
        assert wb["SYNTHETIC"]["A1"].value.startswith("DONNÉES SYNTHÉTIQUES")
        assert wb.properties.title == "Synthetic AFI-shaped data"
    assert all(lot.object.startswith("Objet fictif") for lot in lots_by_id(data_dir).values())
    plan = json.loads((data_dir / "clean" / "plan_2026.json").read_text(encoding="utf-8"))
    assert all(p["object"].startswith("Objet fictif") for k in plan.values() for p in k)


@pytest.mark.parametrize("folder", ["raw", "clean"])
def test_refuses_a_non_empty_target(tmp_path, folder):
    (tmp_path / folder).mkdir()
    (tmp_path / folder / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        write_dataset(tmp_path)
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["keep.txt"]


def test_refuses_the_repository_data_folder():
    target = resolve(Path("data/rassed"))
    existed = target.exists()
    with pytest.raises(ValueError):
        write_dataset(target)
    assert target.exists() == existed
    assert not (target / "SYNTHETIC.md").exists()


def test_contract_returns_counts(tmp_path):
    result = contract.write_synthetic_dataset(tmp_path)
    assert (result.tender_lots, result.plan_items) == (21, 11)
    assert result.as_of == SYNTHETIC_AS_OF == date(2026, 11, 27)
    assert result.data_dir == tmp_path
