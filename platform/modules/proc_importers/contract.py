"""proc_importers public contract: load AFI files into proc_contracts."""
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from kernel.health import ModuleHealth
from modules.proc_contracts.contract import StepConflict
from modules.proc_importers.adapters.tracking_export import (  # noqa: F401  (re-exported)
    CellTooLong, DateOutOfRange, EmptyTable, TooManyLots, TrackingExportError)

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


class TrackingExport(BaseModel):
    file_name: str
    as_of: date
    rows: int
    content: bytes


def export_tracking(actor: str) -> TrackingExport:
    """AFI's tracking table as an xlsx, from the current lots, built by code (no model, nothing sent).
    Writes one content-free audit entry; if that fails, no file is returned. Raises TrackingExportError."""
    from modules.proc_importers.service import export_tracking as _export
    return _export(actor)


class SyntheticDataset(BaseModel):
    data_dir: Path
    as_of: date
    tender_lots: int
    plan_items: int


def write_synthetic_dataset(data_dir: Path, as_of: date | None = None) -> SyntheticDataset:
    """Write an invented, AFI-shaped data set (workbooks and clean JSON) into an empty folder.

    The set is labelled synthetic (SYNTHETIC.md, a SYNTHETIC sheet, "Objet fictif" objects) and holds no
    AFI data. Refuses a non-empty raw/ or clean/ and the repository's own data/rassed folder."""
    from modules.proc_importers import synthetic
    as_of = as_of or synthetic.SYNTHETIC_AS_OF
    lots, items = synthetic.write_dataset(data_dir, as_of)
    return SyntheticDataset(data_dir=data_dir, as_of=as_of, tender_lots=lots, plan_items=items)


class DemoDataset(BaseModel):
    out_dir: Path
    tender_lots: int
    plan_items: int
    awardees_replaced: int           # distinct awardee names replaced by "Titulaire A", "Titulaire B"...
    amounts_rounded: int             # amounts and estimates rounded to two significant figures


def write_demo_dataset(source_clean: Path, out_dir: Path) -> DemoDataset:
    """Build the pseudonymised demo set (#44) from AFI's real clean JSON: awardee names replaced by labels,
    amounts and estimates rounded, every row labelled "démo". Refuses AFI's own folders and a non-empty
    out_dir/clean. Raises DemoLeak (modules.proc_importers.demo) and keeps nothing if a real name remains.
    The output belongs outside git (data/rassed/demo/ is ignored)."""
    from modules.proc_importers import demo
    r = demo.write_demo_dataset(source_clean, out_dir)
    return DemoDataset(out_dir=r.out_dir, tender_lots=r.tender_lots, plan_items=r.plan_items,
                       awardees_replaced=r.awardees_replaced, amounts_rounded=r.amounts_rounded)


def health() -> ModuleHealth:
    from modules.proc_importers.service import health as _health
    return _health()
