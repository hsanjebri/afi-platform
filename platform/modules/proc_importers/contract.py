"""proc_importers public contract: load AFI files into proc_contracts."""
from datetime import date

from pydantic import BaseModel

from kernel.health import ModuleHealth
from modules.proc_contracts.contract import StepConflict

SCHEMA = None  # writes through proc_contracts; owns no tables


class ImportReport(BaseModel):
    as_of: date
    regenerated_from_raw: bool
    tender_lots: int
    plan_items: int
    reapplied_steps: int = 0         # step dates recorded in Rassed, put back after the import (#65)
    conflicts: list[StepConflict] = []   # file date differs from the recorded one: the recorded date is kept
    orphan_events: list[str] = []    # lots with recorded steps that the file no longer contains


def import_afi(from_raw: bool = False) -> ImportReport:
    from modules.proc_importers.service import run_import
    return run_import(from_raw=from_raw)


def health() -> ModuleHealth:
    from modules.proc_importers.service import health as _health
    return _health()
