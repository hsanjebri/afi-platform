"""Import pipeline: raw xlsx -> clean JSON (optional) -> PostgreSQL via proc_contracts."""
import json
from datetime import datetime
from pathlib import Path

from kernel.config import get_settings
from kernel.health import ModuleHealth
from modules.proc_contracts import contract as contracts
from modules.proc_importers.adapters import plan_xlsx, tracking_xlsx
from modules.proc_importers.contract import ImportReport


def regenerate_clean(raw_dir: Path, clean_dir: Path, today: datetime) -> None:
    """Rebuild clean/*.json from AFI's originals (raw is only read)."""
    tracking_xlsx.main(raw_dir, clean_dir, today=today)
    plan_xlsx.main(raw_dir, clean_dir)


def read_clean(clean_dir: Path) -> tuple[list[contracts.TenderLot], list[contracts.PlanItem]]:
    rows = json.loads((clean_dir / "tenders_2026.json").read_text(encoding="utf-8"))
    data = json.loads((clean_dir / "plan_2026.json").read_text(encoding="utf-8"))
    return contracts.TenderLot.from_clean_rows(rows), contracts.PlanItem.from_clean(data)


def run_import(from_raw: bool = False) -> ImportReport:
    s = get_settings()
    today = datetime.combine(s.today(), datetime.min.time())
    if from_raw:
        regenerate_clean(s.raw_dir, s.clean_dir, today)
    lots, items = read_clean(s.clean_dir)
    report = contracts.replace_all(lots, items)
    return ImportReport(as_of=s.today(), regenerated_from_raw=from_raw, **report.model_dump())


def health() -> ModuleHealth:
    s = get_settings()
    raw = sorted(p.name for p in s.raw_dir.glob("*.xlsx")) if s.raw_dir.exists() else []
    clean = (s.clean_dir / "tenders_2026.json").exists() and (s.clean_dir / "plan_2026.json").exists()
    return ModuleHealth(module="proc_importers", status="ok" if clean else "degraded",
                        details={"raw_files": raw, "clean_files_present": clean})
