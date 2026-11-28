"""dalila_tools sheets: one zone or one lot with everything AFI stored about it, every fact cited.

A scalar fact of a zone sheet has a `FieldCitation`; a count cites the rows counted (1 to 50) or a stated aggregate.
Amenity values are returned as stored (labels trimmed only); nothing is converted and no code is interpreted.
"""
from modules.dalila_data.contract import Lot, ServiceDistance, Zone, ZoneAmenity, ZoneIndicator, ZoneOutline
from modules.dalila_tools import provenance, proximity, search, service
from modules.dalila_tools.config import ToolsConfig
from modules.dalila_tools.models import (
    DISTANCE_KINDS, AmenityLine, CodeCount, CountSource, DocumentLine, FieldCitation, LotSheet, LotSheetInput,
    ServiceLine, ZoneSheet, ZoneSheetInput,
)

# Fields of ZoneSheet that are not scalar facts: their items carry their own sources.
NON_SCALAR_FIELDS = frozenset({
    "services", "amenities", "proximity", "documents", "lots_by_state", "code_meanings", "citations", "data_version",
    "config",
})
SCALAR_FIELDS = tuple(name for name in ZoneSheet.model_fields if name not in NON_SCALAR_FIELDS)
_COMPUTED_FIELDS = ("has_outline", "lot_count", "outline_ok_count", "direct_jobs")
# Scalar facts read from the zone row itself. A new scalar field must be added to one of the two lists, else a sheet
# cannot be built: a fact is never published without a citation.
_ZONE_ROW_FIELDS = (
    "code", "name_fr", "name_ar", "governorate_id", "area_total", "area_to_develop", "unit_price", "private_price",
    "price_rate", "created_year", "sanitized", "sanitation_year", "zone_type", "regional_development",
    "location_status",
)


def _label(value: str | None) -> str | None:
    """A name: surrounding whitespace removed, nothing else changed; None when blank."""
    if value is None:
        return None
    return value.strip() or None


def service_lines(rows: list[ServiceDistance], config: ToolsConfig) -> list[ServiceLine]:
    lines = []
    for row in sorted(rows, key=lambda r: (r.category, r.service_id)):
        recorded, straight = proximity.service_facts(row, config)
        lines.append(ServiceLine(
            category=row.category, name=row.service_name, known_category=row.category in config.services.categories,
            recorded=recorded, straight_line=straight,
            sources=[provenance.row_ref("zone_services", "id", row.service_id)],
        ))
    return lines


def _amenity_lines(rows: list[ZoneAmenity], config: ToolsConfig) -> list[AmenityLine]:
    return [
        AmenityLine(
            amenity_id=row.amenity_id, kind=config.amenities.kinds.get(row.amenity_id), label_fr=_label(row.label_fr),
            label_ar=_label(row.label_ar), distance=row.distance, unit=row.unit, value=row.value,
            sources=[provenance.row_ref("zone_amenities", "id", row.id)],
        )
        for row in sorted(rows, key=lambda r: (r.amenity_id, r.id))
    ]


def _citations(
    zone: Zone, outline: ZoneOutline | None, indicator: ZoneIndicator | None, lots: list[Lot], ok_ids: list[int],
) -> list[FieldCitation]:
    zone_row = CountSource(rows=[provenance.row_ref("zones", "code", zone.code)])
    code = zone.code
    computed = {
        "has_outline": (CountSource(rows=[provenance.row_ref("zone_outlines", "zone_code", code)])
                        if outline is not None
                        else provenance.aggregate("zone_outlines", f"zone_outlines with zone_code = {code}", 0)),
        "lot_count": provenance.count_source("lots", "lot_id", [lot.lot_id for lot in lots], f"lots of zone {code}"),
        "outline_ok_count": provenance.count_source(
            "lot_footprints", "lot_id", ok_ids, f"lot outlines with status ok, lots of zone {code}"),
        "direct_jobs": (CountSource(rows=[provenance.row_ref("zone_indicators", "id", indicator.id)])
                        if indicator is not None
                        else provenance.aggregate("zone_indicators", f"zone_indicators with zone_code = {code}", 0)),
    }
    assert set(computed) == set(_COMPUTED_FIELDS)
    sources = {**{name: zone_row for name in _ZONE_ROW_FIELDS}, **computed}
    return [FieldCitation(field=name, source=sources[name]) for name in SCALAR_FIELDS]  # KeyError: no citation


def _lots_by_state(lots: list[Lot], zone_code: int) -> list[CodeCount]:
    buckets: dict[int | None, list[int]] = {}
    for lot in lots:
        buckets.setdefault(lot.state_code, []).append(lot.lot_id)
    keys: list[int | None] = sorted(key for key in buckets if key is not None)
    if None in buckets:
        keys.append(None)
    return [
        CodeCount(code=key, count=len(buckets[key]), source=provenance.count_source(
            "lots", "lot_id", buckets[key],
            f"lots of zone {zone_code} with " + ("no state_code" if key is None else f"state_code = {key}")))
        for key in keys
    ]


def _build_zone(zone: Zone, config: ToolsConfig) -> dict:
    """Every field of the zone sheet except the data version and the configuration reference."""
    reads = service.reads()
    code = zone.code
    outline = reads.zone_outline(code)
    amenity_rows = list(reads.zone_amenities(code))
    documents = reads.zone_documents(code)
    indicator = reads.zone_indicators(code)
    lots = list(reads.list_lots(code))
    services = reads.zone_service_distances([code], None)
    ok_ids = [lot.lot_id for lot in lots if lot.footprint_status == "ok"]
    outline_ok = outline is not None and outline.status == "ok"
    return dict(
        code=code, name_fr=zone.name_fr, name_ar=zone.name_ar, governorate_id=zone.governorate_id,
        area_total=zone.area_total, area_to_develop=zone.area_to_develop, unit_price=zone.unit_price,
        private_price=zone.private_price, price_rate=zone.price_rate, created_year=zone.created_year,
        sanitized=zone.sanitized, sanitation_year=zone.sanitation_year, zone_type=zone.zone_type,
        regional_development=zone.regional_development, location_status=zone.location_status,
        has_outline=outline_ok,
        services=service_lines(services, config), amenities=_amenity_lines(amenity_rows, config),
        proximity=[proximity.kind_proximity(amenity_rows, kind, config, zone_code=code) for kind in DISTANCE_KINDS],
        documents=[
            DocumentLine(doc_type=doc.doc_type, original_name=doc.original_name,
                         sources=[provenance.row_ref("zone_documents", "id", doc.id)])
            for doc in sorted(documents, key=lambda d: d.id)
        ],
        lot_count=len(lots), lots_by_state=_lots_by_state(lots, code), outline_ok_count=len(ok_ids),
        direct_jobs=None if indicator is None else indicator.direct_jobs,
        citations=_citations(zone, outline, indicator, lots, ok_ids),
    )


def zone_sheet(query: ZoneSheetInput) -> ZoneSheet:
    config, config_ref = service.config()

    def read():
        return _build_zone(proximity.subject_zone(query.zone_code), config)

    fields, version = provenance.read_consistently(read)
    return ZoneSheet(**fields, data_version=version, config=config_ref)


def lot_sheet(query: LotSheetInput) -> LotSheet:
    config, config_ref = service.config()

    def read():
        lot, zone = proximity.subject_lot(query.lot_id)
        rows = service.reads().lot_service_distances([lot.lot_id], None)
        return search.lot_facts(lot, zone, config), _build_zone(zone, config), service_lines(rows, config)

    (facts, zone_fields, services), version = provenance.read_consistently(read)
    return LotSheet(
        lot=facts, zone=ZoneSheet(**zone_fields, data_version=version, config=config_ref), services=services,
        data_version=version, config=config_ref,
    )
