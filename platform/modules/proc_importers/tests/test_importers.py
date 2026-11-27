import json
from datetime import datetime

import pytest

from kernel.db import db_available
from kernel.testing import configured_database, guarded_engine, temporary_database
from modules.proc_importers.adapters import plan_xlsx, tracking_xlsx


# The two afi_data checks are real-data-only by nature: they read AFI's real folder (afi_real_data), not the synthetic set.
@pytest.mark.afi_data
def test_raw_reimport_matches_committed_clean(tmp_path, afi_real_data):
    s = afi_real_data
    if not (s.raw_dir / "suivi_ao_2026.xlsx").exists():
        pytest.skip("AFI raw files absent (data/rassed/raw is shared outside git)")
    tracking_xlsx.main(s.raw_dir, tmp_path, today=datetime(2026, 11, 27))
    plan_xlsx.main(s.raw_dir, tmp_path)
    for f in ("tenders_2026.json", "plan_2026.json"):
        new = json.loads((tmp_path / f).read_text(encoding="utf-8"))
        old = json.loads((s.clean_dir / f).read_text(encoding="utf-8"))
        assert new == old, f


@pytest.mark.integration
def test_import_synthetic_set_into_a_temporary_database():
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    from kernel.migrations import upgrade
    from modules.proc_importers.contract import import_afi
    with temporary_database() as url:
        upgrade(engine=guarded_engine(url))
        with configured_database(url):
            report = import_afi()
            assert (report.tender_lots, report.plan_items) == (21, 11)
            assert import_afi().tender_lots == 21  # idempotent


@pytest.mark.afi_data
def test_our_j_dates_equal_afi_tracking_table(afi_real_data):
    s = afi_real_data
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
