"""The facts that become individuals: read from the imported Dalila data through its contract, nothing else kept."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from modules.dalila_data import contract as data
from modules.dalila_ontology.contract import ImportChanged

SYNTHETIC_ABOX = Path(__file__).with_name("probes") / "synthetic_abox.json"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AmenityFacts(_Model):
    amenity_id: int
    label_fr: str | None
    label_ar: str | None


class ZoneFacts(_Model):
    code: int
    name_fr: str | None
    name_ar: str | None
    amenities: tuple[AmenityFacts, ...]
    service_categories: tuple[str, ...]


class ImportFacts(_Model):
    zones: tuple[ZoneFacts, ...]
    source_import_run: str | None


class FactsReader(Protocol):
    def import_run(self) -> str | None: ...
    def zones(self) -> list[ZoneFacts]: ...


class DalilaReader:
    """Reads visible zones only, and of each row only the fields the graph may hold (names, amenity labels, categories)."""

    def import_run(self) -> str | None:
        report = data.last_import()
        return report.run_id if report is not None else None

    def zones(self) -> list[ZoneFacts]:
        facts = []
        for zone in data.list_zones(visible_only=True):
            if not zone.visible:
                continue
            amenities = tuple(sorted(
                (AmenityFacts(amenity_id=a.amenity_id, label_fr=a.label_fr, label_ar=a.label_ar)
                 for a in data.zone_amenities(zone.code)),
                key=lambda a: (a.amenity_id, a.label_fr or "", a.label_ar or ""),
            ))
            categories = tuple(sorted({s.category for s in data.zone_services(zone.code)}))
            facts.append(ZoneFacts(code=zone.code, name_fr=zone.name_fr, name_ar=zone.name_ar,
                                   amenities=amenities, service_categories=categories))
        return sorted(facts, key=lambda z: z.code)


def read_facts(reader: FactsReader | None = None) -> ImportFacts:
    """Read the facts between two import-run reads; one retry if an import committed meanwhile, then refuse."""
    reader = reader or DalilaReader()
    for _attempt in range(2):
        before = reader.import_run()
        zones = reader.zones()
        if reader.import_run() == before:
            return ImportFacts(zones=tuple(zones), source_import_run=before)
    raise ImportChanged("import_changed")


@dataclass(frozen=True)
class SyntheticInput:
    facts: ImportFacts
    amenity_kinds: dict[int, str]
    service_categories: tuple[str, ...]


def load_synthetic_input(path: Path | None = None) -> SyntheticInput:
    """The invented A-box input shipped as package data (same shape the build consumes)."""
    raw = json.loads((path or SYNTHETIC_ABOX).read_text(encoding="utf-8"))
    facts = ImportFacts(zones=tuple(ZoneFacts(**z) for z in raw["zones"]),
                        source_import_run=raw["source_import_run"])
    return SyntheticInput(facts=facts, amenity_kinds={int(k): v for k, v in raw["amenity_kinds"].items()},
                          service_categories=tuple(raw["service_categories"]))
