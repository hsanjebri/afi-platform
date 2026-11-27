"""Read-only storage straight from data/rassed/clean (tests, demo without Docker)."""
import json
from pathlib import Path

from kernel.config import get_settings
from modules.proc_contracts.contract import PlanItem, TenderLot


class JsonRepository:
    """Read-only, straight from data/rassed/clean (tests, demo without Docker)."""

    def __init__(self, clean_dir: Path | None = None):
        self.clean_dir = clean_dir or get_settings().clean_dir

    def list_lots(self) -> list[TenderLot]:
        rows = json.loads((self.clean_dir / "tenders_2026.json").read_text(encoding="utf-8"))
        return TenderLot.from_clean_rows(rows)

    def list_plan(self) -> list[PlanItem]:
        data = json.loads((self.clean_dir / "plan_2026.json").read_text(encoding="utf-8"))
        return PlanItem.from_clean(data)
