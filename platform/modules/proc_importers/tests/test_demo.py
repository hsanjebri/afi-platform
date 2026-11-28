"""Pseudonymised demo data set (#44): built from the session's synthetic set, never from AFI's files.

The real-data check (no real name left in a demo built from AFI's files) is marked afi_data.
"""
import json
import math
import re
from pathlib import Path

import pytest

from kernel.config import get_settings, resolve
from modules.proc_contracts.contract import PlanItem, TenderLot
from modules.proc_importers import demo
from modules.proc_importers.contract import write_demo_dataset
from modules.proc_importers.demo import (
    LABEL, UNSUCCESSFUL, DemoLeak, awardee_label, pseudonymise_plan, pseudonymise_tenders, round_significant,
)


# ---- rounding and labels ------------------------------------------------------------
@pytest.mark.parametrize("value, expected", [
    (15061735.738, 15_000_000), (14575354.538, 15_000_000), (107338, 110_000), (21170.1, 21_000),
    (1121, 1100), (11500, 12_000), (70, 70), (9.95, 9.9), (0.0123, 0.012),
    (150, 150), (155, 160), (145, 150), (-2549, -2500), (0, 0), (None, None),
])
def test_round_significant(value, expected):
    result = round_significant(value)
    assert result == expected or (result is not None and math.isclose(result, expected, rel_tol=1e-12))


def test_round_significant_refuses_non_finite():
    with pytest.raises(ValueError):
        round_significant(float("inf"))
    with pytest.raises(ValueError):
        round_significant(float("nan"))


def test_awardee_labels():
    assert [awardee_label(i) for i in (0, 1, 25, 26, 27, 51, 52)] == [
        "Titulaire A", "Titulaire B", "Titulaire Z", "Titulaire AA", "Titulaire AB", "Titulaire AZ", "Titulaire BA"]


def test_same_name_same_label_in_order_of_first_appearance():
    rows = [{"row": 9, "awardee": "Société Zeta", "amount_tnd": 1234.5},
            {"row": 8, "awardee": "Bureau Alpha ", "amount_tnd": None},
            {"row": 10, "awardee": "Bureau Alpha", "amount_tnd": 99999},
            {"row": 11, "awardee": UNSUCCESSFUL, "amount_tnd": None},
            {"row": 12, "awardee": None, "amount_tnd": None},
            {"row": 13, "awardee": "  ", "amount_tnd": None}]
    out, names, rounded = pseudonymise_tenders(rows)
    assert [r["awardee"] for r in out] == ["Titulaire A", "Titulaire B", "Titulaire A", UNSUCCESSFUL, None, "  "]
    assert names == ["Bureau Alpha", "Société Zeta"] and rounded == 2
    assert [r["amount_tnd"] for r in out[:3]] == [None, 1200, 100_000]
    assert all(r["dataset"] == LABEL for r in out)
    assert rows[0]["awardee"] == "Société Zeta"                    # input untouched


def test_plan_estimates_rounded_and_labelled():
    out, rounded = pseudonymise_plan({"tenders": [{"n": 1, "estimated_cost_kdt": 1121}],
                                      "consultations": [{"n": 1, "estimated_cost_kdt": None}]})
    assert out["tenders"][0]["estimated_cost_kdt"] == 1100 and rounded == 1
    assert out["consultations"][0]["dataset"] == LABEL


# ---- the written set ----------------------------------------------------------------
def synthetic_clean() -> Path:
    return get_settings().clean_dir          # the session's generated synthetic set (conftest)


def test_demo_set_loads_like_real_clean_data(tmp_path):
    report = write_demo_dataset(synthetic_clean(), tmp_path / "demo")
    clean = tmp_path / "demo" / "clean"
    rows = json.loads((clean / "tenders_2026.json").read_text(encoding="utf-8"))
    plan = json.loads((clean / "plan_2026.json").read_text(encoding="utf-8"))
    lots, items = TenderLot.from_clean_rows(rows), PlanItem.from_clean(plan)
    assert (report.tender_lots, report.plan_items) == (len(lots), len(items))
    assert report.awardees_replaced >= 1 and report.amounts_rounded >= 1
    assert all(r["dataset"] == LABEL for r in rows)
    assert "démo" in (tmp_path / "demo" / "DEMO.md").read_text(encoding="utf-8")
    real = json.loads((synthetic_clean() / "tenders_2026.json").read_text(encoding="utf-8"))
    names = {r["awardee"] for r in real if r.get("awardee") not in (None, UNSUCCESSFUL)}
    text = (clean / "tenders_2026.json").read_text(encoding="utf-8")
    assert names and not any(n in text for n in names)
    # steps and dates are kept
    assert [(r["n"], r["opening"], r["status"]) for r in rows] == [(r["n"], r["opening"], r["status"])
                                                                   for r in sorted(real, key=lambda x: x["row"])]


def test_refuses_afi_folders_and_a_non_empty_output(tmp_path):
    with pytest.raises(ValueError, match="AFI"):
        write_demo_dataset(synthetic_clean(), resolve(Path("data/rassed")))
    with pytest.raises(ValueError, match="AFI"):
        write_demo_dataset(synthetic_clean(), synthetic_clean())
    out = tmp_path / "demo"
    write_demo_dataset(synthetic_clean(), out)
    with pytest.raises(ValueError, match="overwrite"):
        write_demo_dataset(synthetic_clean(), out)


def test_a_leak_removes_everything(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, "awardee_label", lambda i: "Label")          # break the replacement on purpose
    real = json.loads((synthetic_clean() / "tenders_2026.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(demo, "pseudonymise_tenders", lambda rows: (rows, [r["awardee"] for r in real
                                                                         if r.get("awardee") not in (None, UNSUCCESSFUL)][:1], 0))
    with pytest.raises(DemoLeak):
        write_demo_dataset(synthetic_clean(), tmp_path / "demo")
    assert not (tmp_path / "demo" / "clean" / "tenders_2026.json").exists()
    assert not (tmp_path / "demo" / "DEMO.md").exists()


def test_demo_output_folder_is_ignored_by_git():
    ignore = resolve(Path(".gitignore")).read_text(encoding="utf-8").splitlines()
    assert "data/rassed/demo/" in ignore


def test_leak_check_matches_whole_words_only(tmp_path):
    (tmp_path / "a.json").write_text('{"kind": "supplies_services", "awardee": "Titulaire A"}', encoding="utf-8")
    assert not demo._found("CES", tmp_path)
    (tmp_path / "b.json").write_text('{"awardee": "ces"}', encoding="utf-8")
    assert demo._found("CES", tmp_path)


def test_cli(tmp_path, capsys):
    from app.cli import main
    assert main(["demo-data", "--out", str(tmp_path / "d")]) == 0
    assert "Ne pas versionner" in capsys.readouterr().out
    assert main(["demo-data", "--out", str(tmp_path / "d")]) == 2
    assert "overwrite" in capsys.readouterr().err


# ---- real data -----------------------------------------------------------------------
@pytest.mark.afi_data
def test_no_real_name_in_a_demo_built_from_afi_files(afi_real_data, tmp_path):
    report = write_demo_dataset(afi_real_data.clean_dir, tmp_path / "demo")
    real = json.loads((afi_real_data.clean_dir / "tenders_2026.json").read_text(encoding="utf-8"))
    names = {r["awardee"].strip() for r in real if r.get("awardee") and r["awardee"].strip() != UNSUCCESSFUL}
    text = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "demo").rglob("*") if p.is_file())
    assert report.awardees_replaced == len(names) and names
    assert not any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.IGNORECASE) for n in names)
    rows = json.loads((tmp_path / "demo" / "clean" / "tenders_2026.json").read_text(encoding="utf-8"))
    assert len(rows) == len(real)
    assert all(r["amount_tnd"] is None or len(str(int(r["amount_tnd"])).rstrip("0")) <= 2 for r in rows)
