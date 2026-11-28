"""Import pipeline: raw xlsx -> clean JSON (optional) -> PostgreSQL via proc_contracts."""
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from kernel.config import get_settings
from kernel.events import Event, bus
from kernel.health import ModuleHealth
from modules.audit import contract as audit
from modules.proc_contracts import contract as contracts
from modules.proc_importers.adapters import plan_xlsx, tracking_xlsx
from modules.proc_importers.contract import ImportReport

logger = logging.getLogger(__name__)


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
    result = ImportReport(as_of=s.today(), regenerated_from_raw=from_raw, **report.model_dump())
    committed_lots = contracts.list_tenders()
    committed_plan = contracts.list_plan()
    run_id = _run_id(result, report, committed_lots, committed_plan)
    bus.publish(Event("proc_importers.import_completed", {
        "run_id": run_id, "as_of": result.as_of.isoformat(), "regenerated_from_raw": from_raw,
        "tender_lots": result.tender_lots, "plan_items": result.plan_items,
        "reapplied_steps": result.reapplied_steps, "conflicts": len(result.conflicts),
        "orphan_events": len(result.orphan_events),
        "session_ref": None, "session_key_fp": None, "actor_kind": "system"}, "proc_importers"))
    _write(audit.AuditEvent(
        dedupe_key=f"proc_importers.import_run:{run_id}",
        at=datetime.now(timezone.utc),
        actor="system", actor_kind="system",
        module="proc_importers", action="proc_importers.import_run",
        target=f"import:{result.as_of.isoformat()}:{run_id[:12]}",
        sources=[audit.SourceRef(kind="document", ref="tenders_2026.json"),
                 audit.SourceRef(kind="document", ref="plan_2026.json")],
        details={"run_id": run_id, "regenerated_from_raw": from_raw,
                 "tender_lots": result.tender_lots, "plan_items": result.plan_items,
                 "reapplied_steps": result.reapplied_steps, "conflicts": len(result.conflicts),
                 "orphan_events": len(result.orphan_events)}))
    return result


def _run_id(result: ImportReport, report: contracts.ReplaceReport,
            lots: list[contracts.TenderLot], plan: list[contracts.PlanItem]) -> str:
    """Digest of what was committed (read back after replace_all), not of the importer's inputs."""
    payload = {
        "as_of": result.as_of.isoformat(),
        "from_raw": result.regenerated_from_raw,
        "replace_report": report.model_dump(mode="json"),
        "committed_lots": [lot.model_dump(mode="json") for lot in sorted(lots, key=lambda x: x.id)],
        "committed_plan": [item.model_dump(mode="json") for item in plan],
    }
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def _write(event: audit.AuditEvent) -> None:
    """Record the entry; a failure logs the four safe values only and raises AuditWriteFailed."""
    try:
        audit.record(event)
    except (audit.AuditRejected, audit.AuditWriteFailed):
        raise
    except Exception as exc:
        error_type = type(exc).__name__
        logger.warning("audit write failed: action=%s target=%s dedupe_key=%s error=%s",
                       event.action, event.target, event.dedupe_key, error_type)
        raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, error_type) from None


def health() -> ModuleHealth:
    s = get_settings()
    raw = sorted(p.name for p in s.raw_dir.glob("*.xlsx")) if s.raw_dir.exists() else []
    clean = (s.clean_dir / "tenders_2026.json").exists() and (s.clean_dir / "plan_2026.json").exists()
    return ModuleHealth(module="proc_importers", status="ok" if clean else "degraded",
                        details={"raw_files": raw, "clean_files_present": clean})
