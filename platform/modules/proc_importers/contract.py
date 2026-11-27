"""proc_importers public contract: load AFI files into proc_contracts."""
from datetime import date

from pydantic import BaseModel

from kernel.health import ModuleHealth

SCHEMA = None  # writes through proc_contracts; owns no tables


class ImportReport(BaseModel):
    as_of: date
    regenerated_from_raw: bool
    tender_lots: int
    plan_items: int


def import_afi(from_raw: bool = False) -> ImportReport:
    from modules.proc_importers.service import run_import
    return run_import(from_raw=from_raw)


def health() -> ModuleHealth:
    from modules.proc_importers.service import health as _health
    return _health()
