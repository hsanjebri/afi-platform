"""dalila_tools proximity: AFI's recorded distance to a port, an airport and a railway station, and the two distances
(recorded and straight line) of an OpenStreetMap service.

Amenities have no geometry: their distance is the recorded value only, never a computed one. A distance is never
guessed: without a usable value the fact is `unknown` with a reason from a closed set, and nothing is converted.
"""
from collections.abc import Collection, Sequence
from decimal import ROUND_HALF_EVEN, Decimal

from modules.dalila_data.contract import GeoPoint, Lot, ServiceDistance, Zone, ZoneAmenity
from modules.dalila_tools import provenance, service
from modules.dalila_tools.config import ToolsConfig
from modules.dalila_tools.models import (
    DISTANCE_KINDS, DistanceFact, FacilityDistance, KindProximity, LotProximityInput, ProximityResult, RowRef,
    SubjectNotFound, ZoneProximityInput,
)

_CENTIMETRE_STEP = Decimal("0.01")


# ---- amenities (port, airport, station) -------------------------------------------------------------------------

def _label(value: str | None) -> str | None:
    """A facility name: surrounding whitespace removed, nothing else changed; None when blank."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _amenity_fact(row: ZoneAmenity, config: ToolsConfig) -> DistanceFact:
    ref = [provenance.row_ref("zone_amenities", "id", row.id)]
    stored_unit = row.unit
    if row.distance is None:
        reason = "no_recorded_value"
    elif row.distance < 0:
        reason = "negative_recorded_value"
    elif stored_unit is None or stored_unit.strip() != config.amenities.distance_unit:
        reason = "unexpected_unit"
    else:
        return DistanceFact(status="known", km=row.distance, method="as_recorded", recorded_unit=stored_unit,
                            sources=ref)
    return DistanceFact(status="unknown", unknown_reason=reason, recorded_unit=stored_unit, sources=ref)


def kind_proximity(rows: Sequence[ZoneAmenity], kind: str, config: ToolsConfig, *, zone_code: int) -> KindProximity:
    """The facilities of one zone for one kind. `rows` are the zone's amenity rows (rows of another amenity id are
    ignored). `zone_code` words the stated zero aggregate of a mapped kind with no row. Known distances come first, ascending, then unknown ones; ties by row id. Nothing is merged."""
    amenity_id = config.amenities.amenity_id_for(kind)
    if amenity_id is None:
        return KindProximity(kind=kind, unknown_reason="no_mapping")  # type: ignore[arg-type]
    mine = [row for row in rows if row.amenity_id == amenity_id]
    if not mine:
        absence = provenance.aggregate(
            "zone_amenities", f"zone_amenities with zone_code = {zone_code} and amenity_id = {amenity_id}", 0)
        return KindProximity(kind=kind, amenity_id=amenity_id, unknown_reason="no_amenity_row",  # type: ignore[arg-type]
                             absence_source=absence)
    pairs = [(row, _amenity_fact(row, config)) for row in mine]
    known = sorted((p for p in pairs if p[1].status == "known"), key=lambda p: (p[1].km, p[0].id))
    unknown = sorted((p for p in pairs if p[1].status != "known"), key=lambda p: p[0].id)
    facilities = [
        FacilityDistance(amenity_id=row.amenity_id, facility_name_fr=_label(row.label_fr),
                         facility_name_ar=_label(row.label_ar), distance=fact)
        for row, fact in known + unknown
    ]
    sources: list[RowRef] = [ref for _, fact in known + unknown for ref in fact.sources]
    return KindProximity(kind=kind, amenity_id=amenity_id, facilities=facilities,  # type: ignore[arg-type]
                         nearest_km=known[0][1].km if known else None, sources=sources)


# ---- OpenStreetMap services -------------------------------------------------------------------------------------

def _inside(point: GeoPoint, config: ToolsConfig) -> bool:
    box = config.services.plausibility_box
    return box.min_lon <= point.lon <= box.max_lon and box.min_lat <= point.lat <= box.max_lat


def service_facts(row: ServiceDistance, config: ToolsConfig) -> tuple[DistanceFact, DistanceFact]:
    """(recorded, straight line) facts of one service row. The recorded one is AFI's stored `distance_km`; the straight
    line is the geodesic distance the data module computed from two valid points, in km rounded to 0.01 (half to even),
    dropped when a point lies outside the plausibility box."""
    service_ref = provenance.row_ref("zone_services", "id", row.service_id)
    if row.recorded_km is None:
        recorded = DistanceFact(status="unknown", unknown_reason="no_recorded_value", recorded_source=row.source,
                                recorded_manual=row.manual, sources=[service_ref])
    elif row.recorded_km < 0:
        recorded = DistanceFact(status="unknown", unknown_reason="negative_recorded_value",
                                recorded_source=row.source, recorded_manual=row.manual, sources=[service_ref])
    else:
        recorded = DistanceFact(status="known", km=row.recorded_km, method="as_recorded", recorded_source=row.source,
                                recorded_manual=row.manual, sources=[service_ref])

    if row.subject_kind == "zone":
        measured_from = "zone_location"
        subject_refs = [provenance.row_ref("zones", "code", row.zone_code)]
    else:
        measured_from = "lot_centroid"
        subject_refs = [provenance.row_ref("lots", "lot_id", row.subject_id)]
        if row.subject_point_status != "missing":
            subject_refs.append(provenance.row_ref("lot_footprints", "lot_id", row.subject_id))
    refs = [service_ref, *subject_refs]

    reason: str | None = None
    if row.subject_point_status != "ok":
        reason = f"subject_location_{row.subject_point_status}"
    elif row.service_point_status != "ok":
        reason = f"service_location_{row.service_point_status}"
    elif row.subject_point is None or row.service_point is None or row.geodesic_m is None:
        reason = "no_geodesic_value"
    elif not (_inside(row.subject_point, config) and _inside(row.service_point, config)):
        reason = "outside_plausibility_box"
    else:
        metres = Decimal(str(row.geodesic_m))
        if not metres.is_finite() or metres < 0:
            reason = "no_geodesic_value"
    if reason is not None:
        return recorded, DistanceFact(status="unknown", unknown_reason=reason, sources=refs)
    km = (metres / 1000).quantize(_CENTIMETRE_STEP, rounding=ROUND_HALF_EVEN)
    return recorded, DistanceFact(status="known", km=km, method="geodesic", measured_from=measured_from,  # type: ignore[arg-type]
                                  sources=refs)


# ---- subjects ---------------------------------------------------------------------------------------------------

def subject_zone(zone_code: int) -> Zone:
    """The zone, or SubjectNotFound: `not_found` for an unknown code, `zone_hidden` for a hidden zone."""
    zone = service.reads().get_zone(zone_code)
    if zone is None:
        raise SubjectNotFound("not_found", "no such zone")
    if not zone.visible:
        raise SubjectNotFound("zone_hidden", "the zone is not served")
    return zone


def subject_lot(lot_id: int) -> tuple[Lot, Zone]:
    """The lot and its zone, or SubjectNotFound: `not_found` (no such lot), `zone_withheld` (the lot has no zone code),
    `zone_unknown` (its zone code is not in the zones), `zone_hidden`."""
    reads = service.reads()
    lot = reads.get_lot(lot_id)
    if lot is None:
        raise SubjectNotFound("not_found", "no such lot")
    if lot.zone_code is None:
        raise SubjectNotFound("zone_withheld", "the lot's zone is withheld")
    zone = reads.get_zone(lot.zone_code)
    if zone is None:
        raise SubjectNotFound("zone_unknown", "the lot's zone is not known")
    if not zone.visible:
        raise SubjectNotFound("zone_hidden", "the zone is not served")
    return lot, zone


# ---- tools ------------------------------------------------------------------------------------------------------

def _kinds_for(kind: str | None) -> tuple[str, ...]:
    return DISTANCE_KINDS if kind is None else (kind,)


def _kinds_of_zone(zone_code: int, kinds: Collection[str], config: ToolsConfig) -> list[KindProximity]:
    ids = [i for i in (config.amenities.amenity_id_for(k) for k in kinds) if i is not None]
    rows = service.reads().list_zone_amenities([zone_code], ids) if ids else []
    return [kind_proximity(rows, k, config, zone_code=zone_code) for k in kinds]


def zone_proximity(query: ZoneProximityInput) -> ProximityResult:
    config, config_ref = service.config()
    kinds = _kinds_for(query.kind)

    def read():
        zone = subject_zone(query.zone_code)
        return zone.code, _kinds_of_zone(zone.code, kinds, config)

    (zone_code, result), version = provenance.read_consistently(read)
    return ProximityResult(subject_kind="zone", subject_id=query.zone_code, zone_code=zone_code, kinds=result,
                           data_version=version, config=config_ref)


def lot_proximity(query: LotProximityInput) -> ProximityResult:
    """The recorded distances belong to the lot's zone: the result says scope "zone"."""
    config, config_ref = service.config()
    kinds = _kinds_for(query.kind)

    def read():
        _, zone = subject_lot(query.lot_id)
        return zone.code, _kinds_of_zone(zone.code, kinds, config)

    (zone_code, result), version = provenance.read_consistently(read)
    return ProximityResult(subject_kind="lot", subject_id=query.lot_id, zone_code=zone_code, kinds=result,
                           data_version=version, config=config_ref)
