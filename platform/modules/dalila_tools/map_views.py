"""dalila_tools map views (#198): the markers, one zone, its lots and one lot, as the map screen reads them.

Only visible and known zones are served (`proximity.subject_zone` / `subject_lot`); a geometry is served only when
its status is `ok`; a centre is AFI's stored location, never a computed centroid; footprints are matched on the lot
identifier only, so orphans are listed apart; codes stay uninterpreted and no language model is called.
"""
from modules.dalila_data.contract import Footprint, Lot, Zone, ZoneOutline
from modules.dalila_tools import provenance, proximity, service, sheets
from modules.dalila_tools.models import (
    DataChanged, LotDetail, LotOnMap, LotProximityInput, LotSheetInput, MapShape, ZoneLots, ZoneMap, ZoneMarker,
    ZoneMarkers, ZoneSheet,
)


def _outline_shape(outline: ZoneOutline) -> MapShape:
    return MapShape(status=outline.status, geometry=outline.geometry if outline.status == "ok" else None,
                    sources=[provenance.row_ref("zone_outlines", "zone_code", outline.zone_code)])


def _footprint_shape(footprint: Footprint) -> MapShape:
    return MapShape(status=footprint.status, geometry=footprint.geometry if footprint.status == "ok" else None,
                    sources=[provenance.row_ref("lot_footprints", "lot_number", footprint.lot_number)])


def _marker(zone: Zone) -> ZoneMarker:
    centre = zone.location if zone.location_status == "ok" else None
    return ZoneMarker(code=zone.code, name_fr=zone.name_fr, name_ar=zone.name_ar, centre=centre,
                      centre_status=zone.location_status, has_outline=zone.has_outline,
                      sources=[provenance.row_ref("zones", "code", zone.code)])


def _lot_on_map(lot: Lot, footprints: list[MapShape]) -> LotOnMap:
    return LotOnMap(lot_id=lot.lot_id, lot_number=lot.lot_number, state_code=lot.state_code,
                    footprint_status=lot.footprint_status, footprints=footprints,
                    sources=[provenance.row_ref("lots", "lot_id", lot.lot_id)])


# ---- reads -----------------------------------------------------------------------------------------------------

def zone_markers() -> ZoneMarkers:
    """Every visible zone as a marker, ordered by code, with its recorded centre and its outline flag."""

    def read() -> list[ZoneMarker]:
        return [_marker(zone) for zone in sorted(service.reads().list_zones(visible_only=True), key=lambda z: z.code)]

    zones, version = provenance.read_consistently(read)
    return ZoneMarkers(zones=zones, data_version=version)


def zone_map(zone_code: int) -> ZoneMap:
    """One visible zone: its outline row (if any) and its full sheet."""
    config, config_ref = service.config()

    def read():
        zone = proximity.subject_zone(zone_code)
        outline = service.reads().zone_outline(zone.code)
        return None if outline is None else _outline_shape(outline), sheets._build_zone(zone, config)

    (outline, fields), version = provenance.read_consistently(read)
    return ZoneMap(outline=outline, sheet=ZoneSheet(**fields, data_version=version, config=config_ref),
                   data_version=version)


def zone_lots(zone_code: int) -> ZoneLots:
    """The lots of one visible zone with their footprints; footprints with no lot identifier are listed apart."""

    def read():
        zone = proximity.subject_zone(zone_code)
        reads = service.reads()
        lots = reads.list_lots(zone.code)
        by_lot: dict[int, list[MapShape]] = {}
        unmatched: list[MapShape] = []
        for footprint in reads.lot_footprints(zone.code):
            shape = _footprint_shape(footprint)
            if footprint.lot_id is None:
                unmatched.append(shape)
            else:
                by_lot.setdefault(footprint.lot_id, []).append(shape)
        rows = [_lot_on_map(lot, by_lot.pop(lot.lot_id, [])) for lot in lots]
        return zone.code, rows, unmatched

    (code, lots, unmatched), version = provenance.read_consistently(read)
    return ZoneLots(zone_code=code, lots=lots, unmatched_footprints=unmatched, data_version=version)


def lot_detail(lot_id: int) -> LotDetail:
    """One lot: its sheet and the recorded distances of its zone (`scope="zone"`, never measured from the lot)."""
    for _attempt in range(2):
        sheet = sheets.lot_sheet(LotSheetInput(lot_id=lot_id))
        proximity_result = proximity.lot_proximity(LotProximityInput(lot_id=lot_id))
        if sheet.data_version.run_id == proximity_result.data_version.run_id:
            return LotDetail(sheet=sheet, proximity=proximity_result, data_version=sheet.data_version)
    raise DataChanged("the Dalila data changed twice while reading")
