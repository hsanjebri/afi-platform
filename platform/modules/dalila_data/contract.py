"""dalila_data: AFI's zones and lots, imported from the database dump into our own PostgreSQL (schema `dalila_data`).

Dalila reads zones, lots, lot outlines, nearby services, amenities, indicators and documents through this contract only.
The import (stage A: throwaway MariaDB and pgloader into a staging schema; stage B: our code builds the typed tables)
is one repeatable command and never leaves a half-built database. Geometry that cannot be read is recorded and
counted, never guessed. Conversation and contact tables are loaded, declared `personal`, and not exposed here; the
knowledge table is exposed only redacted and reviewed, through `list_knowledge_redacted`.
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
from modules.guards.contract import PersonalDataKind  # contract-to-contract: the one allowed door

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

# Tables of the admin console overlay (migration 0003): text already checked clean by code, not part of the dump.
OVERLAY_TABLE_LEVELS: Mapping[str, DataLevel] = MappingProxyType({
    "knowledge_edits": "internal",
    "knowledge_edit_audit": "internal",
})

EXPOSED_TABLES: frozenset[str] = frozenset({
    "zones", "zone_outlines", "lots", "lot_footprints", "zone_services", "zone_amenities", "zone_documents",
    "zone_indicators",
})

# The knowledge table stays `personal`; only its redacted, reviewed projection is `confidential`.
KNOWLEDGE_LEVEL: DataLevel = "confidential"
KNOWLEDGE_REDACTION_SCHEME = "guards.redact_personal_data/2+known_names:lot_holders.promoter"

KnowledgeHold = Literal["inactive", "pending_review", "changed_since_review", "refused"]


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


AreaColumn = Literal["area_subdivided", "area_staked", "area_sold"]
LotExclusion = Literal["zone_withheld", "zone_unknown", "zone_hidden"]


class LotFilter(_Model):
    """Criteria of `search_lots`. `None` means no filter; an empty list matches nothing. Codes are the raw integers AFI
    stores. Bounds are inclusive and a NULL area fails any bound."""
    zone_codes: list[int] | None = None
    governorate_ids: list[int] | None = None
    state_codes: list[int] | None = None
    nature_codes: list[int] | None = None
    step_codes: list[int] | None = None
    area_column: AreaColumn = "area_subdivided"
    min_area: int | None = None
    max_area: int | None = None
    with_footprint_only: bool = False  # footprint_status == 'ok'
    visible_zones_only: bool = True


class LotSearch(_Model):
    lots: list[Lot]  # order: zone_code, lot_number, lot_id
    total: int  # matches before the limit
    excluded: dict[LotExclusion, int]  # lots left out because of their zone, by reason; zero counts are omitted


class ServiceDistance(_Model):
    """One service row of a zone seen from a zone or from a lot. `recorded_km` is AFI's stored value, as stored;
    `geodesic_m` is a straight line on the WGS84 ellipsoid, present only when both points have status `ok`."""
    subject_kind: Literal["zone", "lot"]
    subject_id: int  # zone code or lot id
    zone_code: int
    service_id: int
    category: str
    service_name: str | None = None
    recorded_km: Decimal | None = None
    source: str
    manual: bool
    subject_point: GeoPoint | None = None  # zone location, or the lot's footprint centroid; only when ok
    subject_point_status: GeometryStatus  # zones.location_status, or the lot's footprint_status ('missing' without outline)
    service_point: GeoPoint | None = None
    service_point_status: GeometryStatus
    geodesic_m: float | None = None


class ImportReport(_Model):
    run_id: str
    finished_at: datetime
    source_sha256: str | None = None
    content_sha256: str
    rows: dict[str, int]
    issues: dict[str, int]


class KnowledgeEntry(_Model):
    """One reviewable row of the knowledge table, redacted and carrying the hash a person reviewed."""

    id: int
    lang: str
    question: str  # redacted
    answer: str  # redacted (from `reponse`)
    keywords: str | None  # redacted (from `mots_cles`); None when NULL or blank after redaction
    updated_at: datetime | None
    content_sha256: str  # sha256 hex of the redaction scheme and the three redacted fields
    removed: dict[PersonalDataKind, int]  # summed over the three fields; zero counts omitted
    reviewed_on: date  # from the review file's ruling
    level: Literal["confidential"] = "confidential"


class KnowledgeExport(_Model):
    import_run_id: str | None
    entries: list[KnowledgeEntry]  # order: id
    held: dict[KnowledgeHold, int]  # rows left out, by reason; zero counts omitted


KnowledgeEditReason = Literal[
    "personal_data", "empty", "too_long", "invalid_actor", "unknown_entry", "unknown_edit", "already_undone",
]
MAX_ACTOR_CHARS = 100
MAX_QUESTION_CHARS = 300
MAX_ANSWER_CHARS = 4000
MAX_KEYWORDS = 20
MAX_KEYWORD_CHARS = 50


class KnowledgeEdit(_Model):
    """One person's correction of a knowledge entry, redacted-clean by construction (personal data is refused)."""

    edit_id: str
    entry_id: str
    question: str
    answer: str
    keywords: list[str]
    by: str
    at: datetime
    undone: bool = False
    undone_by: str | None = None
    undone_at: datetime | None = None


class KnowledgeEditRefused(Exception):
    """The edit or the undo was refused; nothing was stored. `reason` is a fixed code, never the input text."""

    def __init__(self, reason: KnowledgeEditReason):
        super().__init__(reason)
        self.reason = reason


class KnowledgeEditAuditPending(Exception):
    """The edit is stored but its audit event could not be written yet; the next call replays it."""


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
    def search_lots(self, filter: LotFilter, *, limit: int | None = None) -> LotSearch: ...
    def list_zone_amenities(self, zone_codes: Collection[int],
                            amenity_ids: Collection[int] | None = None) -> list[ZoneAmenity]: ...
    def zone_service_distances(self, zone_codes: Collection[int],
                               categories: Collection[str] | None = None) -> list[ServiceDistance]: ...
    def lot_service_distances(self, lot_ids: Collection[int],
                              categories: Collection[str] | None = None) -> list[ServiceDistance]: ...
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


def search_lots(filter: LotFilter, *, limit: int | None = None) -> LotSearch:
    from modules.dalila_data import service
    return service.source().search_lots(filter, limit=limit)


def list_zone_amenities(zone_codes: Collection[int], amenity_ids: Collection[int] | None = None) -> list[ZoneAmenity]:
    from modules.dalila_data import service
    return service.source().list_zone_amenities(zone_codes, amenity_ids)


def zone_service_distances(zone_codes: Collection[int],
                           categories: Collection[str] | None = None) -> list[ServiceDistance]:
    from modules.dalila_data import service
    return service.source().zone_service_distances(zone_codes, categories)


def lot_service_distances(lot_ids: Collection[int],
                          categories: Collection[str] | None = None) -> list[ServiceDistance]:
    from modules.dalila_data import service
    return service.source().lot_service_distances(lot_ids, categories)


def last_import() -> ImportReport | None:
    from modules.dalila_data import service
    return service.source().last_import()


def list_knowledge_redacted() -> KnowledgeExport:
    """The knowledge table's active rows, redacted and exported only when a person reviewed their hash.

    No model is called. `held` counts the rows left out by reason; an empty review file exports nothing.
    """
    from modules.dalila_data import service
    return service.list_knowledge_redacted()


def propose_knowledge_edit(entry_id: str, question: str, answer: str, keywords: list[str], *, by: str,
                           now: datetime) -> KnowledgeEdit:
    """A person corrects a knowledge entry. The text is checked by code (bounds, personal data), never by a model.

    Raises `KnowledgeEditRefused` (nothing stored) or `KnowledgeEditAuditPending` (stored, audit replayed later).
    From now on `list_knowledge_redacted` returns this text for the entry, until the edit is undone.
    """
    from modules.dalila_data import knowledge_edit
    return knowledge_edit.propose(entry_id, question, answer, keywords, by=by, now=now)


def list_knowledge_edits(entry_id: str | None = None, limit: int = 50) -> list[KnowledgeEdit]:
    """Edits newest first, undone ones included; `limit` is clamped to 1..200."""
    from modules.dalila_data import knowledge_edit
    return knowledge_edit.list_edits(entry_id, limit)


def undo_knowledge_edit(edit_id: str, *, by: str, now: datetime) -> KnowledgeEdit:
    """Withdraw an edit at once: the previous text (or the original) is exported again. Audited."""
    from modules.dalila_data import knowledge_edit
    return knowledge_edit.undo(edit_id, by=by, now=now)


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
