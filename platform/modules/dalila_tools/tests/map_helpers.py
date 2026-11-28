"""Shared fakes of the map reads (#198): invented zones, lots, footprints and one import report, no SQL here.

A zone, a lot or a footprint built here carries no AFI data: names are `Zone 1`, numbers are `A1`, coordinates sit
near (1.0, 1.0).
"""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal

from modules.dalila_data.contract import (
    Footprint, GeoPoint, ImportReport, Lot, ServiceDistance, Zone, ZoneAmenity, ZoneDocument, ZoneIndicator,
    ZoneOutline,
)
from modules.dalila_tools import service
from modules.dalila_tools.config import load_config

CONFIG, CONFIG_REF = load_config()
INSIDE = GeoPoint(lon=1.0, lat=1.0)
FINISHED = datetime(2026, 1, 1, tzinfo=UTC)
SQUARE = {"type": "Polygon", "coordinates": [[[1.0, 1.0], [1.1, 1.0], [1.1, 1.1], [1.0, 1.0]]]}


def make_zone(code=1, *, visible=True, location=INSIDE, location_status="ok", has_outline=False, **kw):
    return Zone(code=code, name_fr=f"Zone {code}", name_ar=f"منطقة {code}", visible=visible, sanitized=True,
                location=location, location_status=location_status, has_outline=has_outline, **kw)


def make_lot(lot_id, *, zone_code=1, number=None, state=2, footprint="missing"):
    return Lot(lot_id=lot_id, zone_code_raw="" if zone_code is None else str(zone_code), zone_code=zone_code,
               lot_number=f"L{lot_id}" if number is None else number, state_code=state,
               footprint_status=footprint, centroid=INSIDE if footprint == "ok" else None)


def make_footprint(lot_id, number, *, zone_raw="1", status="ok", geometry=None):
    return Footprint(lot_id=lot_id, zone_code_raw=zone_raw, lot_number=number, status=status,
                     geometry=(SQUARE if geometry is None else geometry) if status == "ok" else None)


class FakeReads:
    """The reads of `dalila_data.contract` the map views use, over invented rows; `imported=False` means no import."""

    def __init__(self, zones=(), lots=(), *, footprints=None, outlines=(), amenities=(), services=(), lot_services=(),
                 documents=(), indicators=(), imported=True, run_ids=None):
        self.zones = {zone.code: zone for zone in zones}
        self.lots = {lot.lot_id: lot for lot in lots}
        self.footprints = {code: list(rows) for code, rows in (footprints or {}).items()}
        self.outlines = {outline.zone_code: outline for outline in outlines}
        self.amenities = list(amenities)
        self.services = list(services)
        self.lot_services = list(lot_services)
        self.documents = list(documents)
        self.indicators = {indicator.zone_code: indicator for indicator in indicators}
        self.imported = imported
        self.run_ids = list(run_ids or ["r1"])
        self.import_calls = 0
        self.list_zones_calls: list[bool] = []
        self.outline_calls: list[int] = []
        self.footprint_calls: list[int] = []

    def last_import(self):
        """Answer the scripted run ids in turn, repeating the last one; `imported=False` means no import."""
        if not self.imported:
            return None
        run_id = self.run_ids[min(self.import_calls, len(self.run_ids) - 1)]
        self.import_calls += 1
        return ImportReport(run_id=run_id, finished_at=FINISHED, content_sha256="d1", rows={}, issues={})

    def list_zones(self, *, visible_only=False):
        self.list_zones_calls.append(visible_only)
        return sorted((zone for zone in self.zones.values() if zone.visible or not visible_only),
                      key=lambda zone: zone.code)

    def get_zone(self, code):
        return self.zones.get(code)

    def get_lot(self, lot_id):
        return self.lots.get(lot_id)

    def list_lots(self, zone_code=None, *, state_codes=None):
        rows = (lot for lot in self.lots.values() if zone_code is None or lot.zone_code == zone_code)
        return sorted(rows, key=lambda lot: (lot.zone_code or 0, lot.lot_number or "", lot.lot_id))

    def lot_footprints(self, zone_code):
        self.footprint_calls.append(zone_code)
        return list(self.footprints.get(zone_code, []))

    def zone_outline(self, code):
        self.outline_calls.append(code)
        return self.outlines.get(code)

    def zone_amenities(self, zone_code):
        return [row for row in self.amenities if row.zone_code == zone_code]

    def list_zone_amenities(self, zone_codes, amenity_ids=None):
        return [row for row in self.amenities if row.zone_code in zone_codes
                and (amenity_ids is None or row.amenity_id in amenity_ids)]

    def zone_documents(self, zone_code):
        return [row for row in self.documents if row.zone_code == zone_code]

    def zone_indicators(self, zone_code):
        return self.indicators.get(zone_code)

    def zone_service_distances(self, zone_codes, categories=None):
        return [row for row in self.services if row.zone_code in zone_codes]

    def lot_service_distances(self, lot_ids, categories=None):
        return [row for row in self.lot_services if row.subject_id in lot_ids]


def fake_world():
    """The fixtures of the map tests: a visible zone 1 with lots, a hidden zone 2, a visible zone 3 without lots."""
    footprints = {
        1: [make_footprint(10, "A1"), make_footprint(10, "A2", zone_raw="0001"), make_footprint(None, "5"),
            make_footprint(11, "B1")],
        3: [make_footprint(None, "Z9", zone_raw="3")],
    }
    zones = [make_zone(1, has_outline=True), make_zone(2, visible=False), make_zone(3, location=None,
                                                                                 location_status="missing")]
    lots = [make_lot(10, number="A1", footprint="ok"), make_lot(11, number="B1"),
            make_lot(12, number="C1", zone_code=2), make_lot(13, number="D1", zone_code=None),
            make_lot(14, number="E1", zone_code=99)]
    return {"zones": zones, "lots": lots, "footprints": footprints,
            "outlines": [ZoneOutline(zone_code=1, status="ok", geometry=SQUARE)]}


@contextmanager
def fake_reads(**kwargs) -> Iterator[FakeReads]:
    """Run the reads of `dalila_tools` over `FakeReads(**kwargs)` and the written configuration."""
    fake = FakeReads(**kwargs)
    with service.use_reads(fake), service.use_config(CONFIG, CONFIG_REF):
        yield fake


def amenity(row_id, amenity_id, zone_code=1, distance="2.5"):
    return ZoneAmenity(id=row_id, zone_code=zone_code, amenity_id=amenity_id, label_fr=f"Amenity {row_id}",
                       label_ar=None, distance=Decimal(distance), unit="km", source="manual", manual=True)


def service_row(service_id, *, zone_code=1, kind="zone", subject_id=None):
    return ServiceDistance(
        subject_kind=kind, subject_id=zone_code if subject_id is None else subject_id, zone_code=zone_code,
        service_id=service_id, category="bank", service_name=f"S{service_id}", recorded_km=Decimal("3.2"),
        source="osm", manual=False, subject_point=INSIDE, subject_point_status="ok", service_point=INSIDE,
        service_point_status="ok", geodesic_m=1234.5)


def document(row_id, zone_code=1):
    return ZoneDocument(id=row_id, zone_code=zone_code, doc_type="plan", file_name=f"plan {row_id}")


def indicator(row_id, zone_code=1, jobs=10):
    return ZoneIndicator(id=row_id, zone_code_raw=str(zone_code), zone_code=zone_code, direct_jobs=jobs)
