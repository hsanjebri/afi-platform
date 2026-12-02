"""Fixtures shared by the catalogue tests: entry and citation builders, a loader, a fake zone reader and the invented
proc_legal texts copied into a temporary directory (never shipped)."""
import shutil
from datetime import UTC, datetime
from pathlib import Path

import yaml

from modules.dalila_data.contract import ImportReport, Zone
from modules.dalila_tools.catalogue import evaluate, load_catalogue
from modules.dalila_tools.models import ProjectProfileInput

FINISHED = datetime(2026, 1, 1, tzinfo=UTC)
FIXTURES = Path(__file__).parents[2] / "proc_legal" / "tests" / "fixtures"
TEXTS = ("fictif_decret_v1_fr.yaml", "fictif_decret_v1_ar.yaml", "fictif_guide_fr.yaml")


def citation(**over) -> dict:
    """A citation that resolves against the invented decree of the proc_legal fixtures (article 1, label legal)."""
    cite = {"text": "Décret fictif de test", "text_id": "fictif-decret-achats", "article": "Art. 1",
            "version": "v1", "quote": "le zorbilon désigne un objet imaginaire"}
    cite.update(over)
    return cite


def cond(field, op, value) -> dict:
    return {"field": field, "op": op, "value": value}


def entry(entry_id="e1", **over) -> dict:
    item = {"id": entry_id, "kind": "incentive", "label": "legal", "status": "active", "citation": citation(),
            "title_fr": "Avantage fictif", "title_ar": "امتياز وهمي",
            "conditions": [cond("project.direct_jobs", "gte", 1)]}
    item.update(over)
    return item


def sector(slug="textile", **over) -> dict:
    """The `sector_labels` value of one slug, citing the invented decree of the proc_legal fixtures."""
    item = {"fr": f"Secteur {slug}", "ar": "قطاع وهمي", "label": "legal", "citation": citation()}
    item.update(over)
    return item


def write_catalogue(tmp_path: Path, entries: list[dict], status="to_confirm", **top) -> Path:
    path = tmp_path / "catalogue.yaml"
    if top.get("sectors") and "sector_labels" not in top:
        top["sector_labels"] = {slug: {"fr": slug, "ar": slug} for slug in top["sectors"]}
    path.write_text(yaml.safe_dump({"status": status, **top, "entries": entries}, allow_unicode=True),
                    encoding="utf-8")
    return path


def load(tmp_path: Path, entries: list[dict], status="to_confirm", **top):
    return load_catalogue(write_catalogue(tmp_path, entries, status, **top))


def only(tmp_path, kind="incentive", sectors=(), **over):
    """A catalogue of one entry; the vocabulary and the amount unit are filled in only when the entry needs them."""
    top: dict = {"sectors": list(sectors)} if sectors else {}
    if any(c["field"] == "project.investment_amount" for c in over.get("conditions", [])):
        top["amount_unit"] = "TND"
    cat, _ = load(tmp_path, [entry(kind=kind, **over)], **top)
    return cat


def outcome_of(tmp_path, condition, sectors=(), **profile):
    cat = only(tmp_path, conditions=[condition], sectors=sectors)
    return evaluate(ProjectProfileInput(**profile), "incentive", cat)[0].checks[0].outcome


class FakeReads:
    def __init__(self, zones: dict[int, Zone]):
        self.zones = zones

    def get_zone(self, code):
        return self.zones.get(code)

    def last_import(self):
        return ImportReport(run_id="r1", finished_at=FINISHED, content_sha256="d1", rows={}, issues={})


def zone(code=7, visible=True, **over) -> Zone:
    data = dict(code=code, visible=visible, sanitized=False, location_status="missing", has_outline=False)
    data.update(over)
    return Zone(**data)


def texts(tmp_path: Path) -> Path:
    """The invented proc_legal texts, copied to a temporary directory."""
    target = tmp_path / "texts"
    target.mkdir(exist_ok=True)
    for name in TEXTS:
        shutil.copy(FIXTURES / name, target / name)
    return target
