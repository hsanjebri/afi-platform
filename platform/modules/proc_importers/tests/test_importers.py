import json
from datetime import datetime

import pytest

from kernel.config import get_settings
from kernel.db import db_available
from modules.proc_importers import plan, tracking


@pytest.mark.afi_data
def test_raw_reimport_matches_committed_clean(tmp_path):
    s = get_settings()
    if not (s.raw_dir / "suivi_ao_2026.xlsx").exists():
        pytest.skip("AFI raw files absent (data/rassed/raw is shared outside git)")
    tracking.main(s.raw_dir, tmp_path, today=datetime(2026, 11, 27))
    plan.main(s.raw_dir, tmp_path)
    for f in ("tenders_2026.json", "plan_2026.json"):
        new = json.loads((tmp_path / f).read_text(encoding="utf-8"))
        old = json.loads((s.clean_dir / f).read_text(encoding="utf-8"))
        assert new == old, f


@pytest.mark.afi_data
@pytest.mark.integration
def test_db_round_trip():
    from modules.proc_contracts.service import JsonRepository, SqlRepository
    if not db_available():
        pytest.skip("PostgreSQL not reachable (docker compose up -d)")
    from modules.proc_importers.service import read_clean
    lots, items = read_clean(get_settings().clean_dir)
    sql = SqlRepository()
    assert sql.replace_all(lots, items) == {"tender_lots": 51, "plan_items": 31}
    assert sql.list_lots() == JsonRepository().list_lots()
    assert sql.replace_all(lots, items) == {"tender_lots": 51, "plan_items": 31}  # idempotent
    assert len(sql.list_plan()) == 31
