"""dalila_data: AFI's zones and lots, imported from the database dump into our own PostgreSQL (schema `dalila_data`).

Dalila reads zones, lots, lot outlines, nearby services, amenities, indicators and documents through this contract only.
The import (stage A: throwaway MariaDB and pgloader into a staging schema; stage B: our code builds the typed tables)
is one repeatable command and never leaves a half-built database. Geometry that cannot be read is recorded and
counted, never guessed. Conversation and contact tables are loaded, declared `personal`, and not exposed here.
"""
from collections.abc import Collection, Mapping
from datetime import date, datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine

from kernel.data_levels import DataLevel
from kernel.health import ModuleHealth

SCHEMA = "dalila_data"  # PostgreSQL schema owned by this module

GeometryStatus = Literal["ok", "invalid", "missing", "unparsable"]

TABLE_LEVELS: Mapping[str, DataLevel] = MappingProxyType({
    "zones": "internal",
    "zone_outlines": "internal",
    "lots": "internal",
    "lot_holders": "personal",
    "lot_footprints": "internal",
    "zone_services": "internal",
    "zone_amenities": "internal",
    "zone_documents": "internal",
    "zone_indicators": "internal",
    "chatbot_logs": "personal",
    "chatbot_needs": "personal",
    "chatbot_reports": "personal",
    "chatbot_knowledge": "personal",
    "chatbot_sources": "internal",
    "import_runs": "internal",
    "import_issues": "internal",
})

EXPOSED_TABLES: frozenset[str] = frozenset({
    "zones", "zone_outlines", "lots", "lot_footprints", "zone_services", "zone_amenities", "zone_documents",
    "zone_indicators",
})


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class GeoPoint(_Model):
    lon: float
    lat: float


class Zone(_Model):
    code: int
    name_ar: str | None = None
    name_fr: str | None = None
    governorate_id: int | None = None
    area_total: int | None = None
    area_to_develop: int | None = None
    regional_development: int | None = None
    zone_type: int | None = None
    level_id: int | None = None
    regional_directorate_id: int | None = None
    unit_price: int | None = None
    private_price: Decimal | None = None
    price_rate: Decimal | None = None
    created_year: int | None = None
    visible: bool
    sanitized: bool
    sanitation_year: int | None = None
    location: GeoPoint | None = None
    location_status: GeometryStatus
    has_outline: bool


class Lot(_Model):
    lot_id: int
    zone_code_raw: str
    zone_code: int | None = None
    lot_number: str | None = None
    lot_count: int | None = None
    area_subdivided: int | None = None
    area_staked: int | None = None
    area_sold: int | None = None
    nature_code: int | None = None
    initial_state_code: int | None = None
    state_code: int | None = None
    valid_code: int | None = None
    step_code: int | None = None
    contract_date: date | None = None
    release_granted: bool | None = None
    release_date: date | None = None
    investment_id: int | None = None
    otc_number: str | None = None
    otc_area: int | None = None
    footprint_status: GeometryStatus
    centroid: GeoPoint | None = None


class Footprint(_Model):
    lot_id: int | None = None
    zone_code_raw: str
    lot_number: str
    status: GeometryStatus
    geometry: dict | None = None  # GeoJSON


class ZoneOutline(_Model):
    zone_code: int
    status: GeometryStatus
    geometry: dict | None = None  # GeoJSON


class ZoneService(_Model):
    id: int
    zone_code: int
    category: str
    name: str | None = None
    location: GeoPoint | None = None
    location_status: GeometryStatus
    distance_km: Decimal | None = None
    source: str
    manual: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ZoneAmenity(_Model):
    id: int
    zone_code: int
    amenity_id: int
    label_ar: str | None = None
    label_fr: str | None = None
    distance: Decimal | None = None
    unit: str | None = None
    value: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ZoneDocument(_Model):
    id: int
    zone_code: int
    doc_type: str
    file_name: str
    original_name: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ZoneIndicator(_Model):
    id: int
    zone_code_raw: str
    zone_code: int | None = None
    direct_jobs: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ImportReport(_Model):
    run_id: str
    finished_at: datetime
    source_sha256: str | None = None
    content_sha256: str
    rows: dict[str, int]
    issues: dict[str, int]


class DalilaSource(Protocol):
    """One method per read function; `DALILA_SOURCE` picks the implementation (see service.source)."""

    def list_zones(self, *, visible_only: bool = False) -> list[Zone]: ...
    def get_zone(self, code: int) -> Zone | None: ...
    def list_lots(self, zone_code: int | None = None, *,
                  state_codes: Collection[int] | None = None) -> list[Lot]: ...
    def get_lot(self, lot_id: int) -> Lot | None: ...
    def lot_footprints(self, zone_code: int) -> list[Footprint]: ...
    def zone_outline(self, code: int) -> ZoneOutline | None: ...
    def zone_services(self, zone_code: int) -> list[ZoneService]: ...
    def zone_amenities(self, zone_code: int) -> list[ZoneAmenity]: ...
    def zone_documents(self, zone_code: int) -> list[ZoneDocument]: ...
    def zone_indicators(self, zone_code: int) -> ZoneIndicator | None: ...
    def last_import(self) -> ImportReport | None: ...


def list_zones(*, visible_only: bool = False) -> list[Zone]:
    from modules.dalila_data import service
    return service.source().list_zones(visible_only=visible_only)


def get_zone(code: int) -> Zone | None:
    from modules.dalila_data import service
    return service.source().get_zone(code)


def list_lots(zone_code: int | None = None, *, state_codes: Collection[int] | None = None) -> list[Lot]:
    from modules.dalila_data import service
    return service.source().list_lots(zone_code, state_codes=state_codes)


def get_lot(lot_id: int) -> Lot | None:
    from modules.dalila_data import service
    return service.source().get_lot(lot_id)


def lot_footprints(zone_code: int) -> list[Footprint]:
    from modules.dalila_data import service
    return service.source().lot_footprints(zone_code)


def zone_outline(code: int) -> ZoneOutline | None:
    from modules.dalila_data import service
    return service.source().zone_outline(code)


def zone_services(zone_code: int) -> list[ZoneService]:
    from modules.dalila_data import service
    return service.source().zone_services(zone_code)


def zone_amenities(zone_code: int) -> list[ZoneAmenity]:
    from modules.dalila_data import service
    return service.source().zone_amenities(zone_code)


def zone_documents(zone_code: int) -> list[ZoneDocument]:
    from modules.dalila_data import service
    return service.source().zone_documents(zone_code)


def zone_indicators(zone_code: int) -> ZoneIndicator | None:
    from modules.dalila_data import service
    return service.source().zone_indicators(zone_code)


def last_import() -> ImportReport | None:
    from modules.dalila_data import service
    return service.source().last_import()


def health() -> ModuleHealth:
    from modules.dalila_data import service
    return service.health()


def load_synthetic(engine: Engine) -> ImportReport:
    """For tests on temporary databases: write the synthetic staging set into `engine`'s database, rebuild the typed
    tables from it and drop the staging schema. Never call it on a real database: it replaces the Dalila tables, so it
    refuses (RuntimeError, nothing written) when an import that came from a source file is already recorded."""
    from sqlalchemy import text

    from modules.dalila_data import build, synthetic
    with engine.connect() as conn:
        real = conn.execute(text("SELECT to_regclass('dalila_data.import_runs') IS NOT NULL")).scalar_one() and conn.execute(
            text("SELECT EXISTS (SELECT 1 FROM dalila_data.import_runs WHERE source_sha256 IS NOT NULL)")).scalar_one()
    if real:
        raise RuntimeError("load_synthetic refused: this database holds an import that came from a source file")
    synthetic.load_synthetic_staging(engine)
    try:
        return build.rebuild(engine)
    finally:
        build.drop_staging(engine)
