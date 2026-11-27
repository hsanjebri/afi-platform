import json
from datetime import datetime

import pytest

from kernel.config import get_settings
from kernel.db import db_available
from modules.proc_importers.adapters import plan_xlsx, tracking_xlsx


@pytest.mark.afi_data
def test_raw_reimport_matches_committed_clean(tmp_path):
    s = get_settings()
    if not (s.raw_dir / "suivi_ao_2026.xlsx").exists():
        pytest.skip("AFI raw files absent (data/rassed/raw is shared outside git)")
    tracking_xlsx.main(s.raw_dir, tmp_path, today=datetime(2026, 11, 27))
    plan_xlsx.main(s.raw_dir, tmp_path)
    for f in ("tenders_2026.json", "plan_2026.json"):
        new = json.loads((tmp_path / f).read_text(encoding="utf-8"))
        old = json.loads((s.clean_dir / f).read_text(encoding="utf-8"))
        assert new == old, f


@pytest.mark.afi_data
@pytest.mark.integration
def test_import_afi_into_db():
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    from modules.proc_importers.contract import import_afi
    report = import_afi()
    assert (report.tender_lots, report.plan_items) == (51, 31)
    assert import_afi().tender_lots == 51  # idempotent


@pytest.mark.afi_data
def test_our_j_dates_equal_afi_tracking_table():
    s = get_settings()
    if not (s.raw_dir / "suivi_ao_2026.xlsx").exists():
        pytest.skip("AFI raw files absent (data/rassed/raw is shared outside git)")
    keys, error = tracking_xlsx.afi_mismatch_keys(s.raw_dir)
    if error:
        pytest.fail(error, pytrace=False)
    if keys:
        pytest.fail(f"{len(keys)} J-dates differ from AFI's table at (row, milestone) {keys}", pytrace=False)


def test_import_report_carries_reapplied_steps(monkeypatch, tmp_path):
    from modules.proc_contracts.contract import ReplaceReport, StepConflict
    from modules.proc_importers import service

    report = ReplaceReport(tender_lots=2, plan_items=1, reapplied_steps=1, orphan_events=["9"],
                           conflicts=[StepConflict(lot_id="12", step="evaluation_report",
                                                   imported=datetime(2026, 11, 20).date(),
                                                   recorded=datetime(2026, 11, 26).date())])
    monkeypatch.setattr(service, "read_clean", lambda clean_dir: ([], []))
    monkeypatch.setattr(service.contracts, "replace_all", lambda lots, items: report)
    out = service.run_import()
    assert (out.tender_lots, out.reapplied_steps, out.orphan_events) == (2, 1, ["9"])
    assert out.conflicts[0].recorded.isoformat() == "2026-11-26"
