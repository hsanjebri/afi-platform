from datetime import datetime, timezone
from decimal import Decimal

import pytest

from modules.dalila_data.contract import GeoPoint, ImportReport, Lot, ServiceDistance, Zone, ZoneAmenity
from modules.dalila_tools import proximity, service
from modules.dalila_tools.config import load_config
from modules.dalila_tools.models import (
    DISTANCE_KINDS, DistanceFact, LotProximityInput, RowRef, SubjectNotFound, ZoneProximityInput,
)

CONFIG, CONFIG_REF = load_config()
AIRPORT, PORT, STATION = 1, 2, 3  # ids of the shipped configuration
INSIDE = GeoPoint(lon=10.0, lat=34.0)
FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)


def amenity(row_id, amenity_id=PORT, distance="12.5", unit="km", label_fr="Port A", label_ar=None, zone_code=7):
    return ZoneAmenity(id=row_id, zone_code=zone_code, amenity_id=amenity_id, label_fr=label_fr, label_ar=label_ar,
                       distance=None if distance is None else Decimal(distance), unit=unit)


def zone(code=7, visible=True):
    return Zone(code=code, visible=visible, sanitized=False, location_status="ok", has_outline=False)


def lot(lot_id=100, zone_code=7):
    return Lot(lot_id=lot_id, zone_code_raw="" if zone_code is None else str(zone_code), zone_code=zone_code,
               footprint_status="missing")


def svc(recorded="3.2", geodesic=1234.5, kind="zone", subject_status="ok", service_status="ok",
        subject_point=INSIDE, service_point=INSIDE, manual=False):
    return ServiceDistance(
        subject_kind=kind, subject_id=7 if kind == "zone" else 100, zone_code=7, service_id=55, category="bank",
        recorded_km=None if recorded is None else Decimal(recorded), source="osm", manual=manual,
        subject_point=subject_point if subject_status == "ok" else None, subject_point_status=subject_status,
        service_point=service_point if service_status == "ok" else None, service_point_status=service_status,
        geodesic_m=geodesic)


class FakeReads:
    def __init__(self, zones=(), lots=(), amenities=()):
        self.zones = {z.code: z for z in zones}
        self.lots = {x.lot_id: x for x in lots}
        self.amenities = list(amenities)
        self.amenity_calls = []

    def last_import(self):
        return ImportReport(run_id="r1", finished_at=FINISHED, content_sha256="d1", rows={}, issues={})

    def get_zone(self, code):
        return self.zones.get(code)

    def get_lot(self, lot_id):
        return self.lots.get(lot_id)

    def list_zone_amenities(self, zone_codes, amenity_ids=None):
        self.amenity_calls.append((list(zone_codes), None if amenity_ids is None else list(amenity_ids)))
        return [a for a in self.amenities if a.zone_code in zone_codes
                and (amenity_ids is None or a.amenity_id in amenity_ids)]


def _config_without(kind):
    kinds = {i: k for i, k in CONFIG.amenities.kinds.items() if k != kind}
    return CONFIG.model_copy(update={"amenities": CONFIG.amenities.model_copy(update={"kinds": kinds})})


def _run(fn, fake):
    with service.use_reads(fake), service.use_config(CONFIG, CONFIG_REF):
        return fn()


# ---- amenities ------------------------------------------------------------------------------------------------

def test_recorded_distance_with_facility_name():
    result = proximity.kind_proximity([amenity(9, distance="12.50", label_fr="  Port A ", label_ar=" ميناء ")], "port", CONFIG, zone_code=7)
    (facility,) = result.facilities
    assert facility.facility_name_fr == "Port A" and facility.facility_name_ar == "ميناء"
    assert facility.distance.km == Decimal("12.50") and str(facility.distance.km) == "12.50"
    assert facility.distance.method == "as_recorded" and facility.distance.status == "known"
    assert facility.distance.sources == [RowRef(table="zone_amenities", column="id", value="9")]
    assert result.nearest_km == Decimal("12.50") and result.amenity_id == PORT


def test_amenity_facts_are_never_geodesic():
    rows = [amenity(1, PORT), amenity(2, PORT, distance=None), amenity(3, PORT, unit="m"), amenity(4, PORT, "-1")]
    for kind in DISTANCE_KINDS:
        rows += [amenity(10 + i, CONFIG.amenities.amenity_id_for(kind)) for i in range(2)]
    for kind in DISTANCE_KINDS:
        for facility in proximity.kind_proximity(rows, kind, CONFIG, zone_code=7).facilities:
            assert facility.distance.method in ("as_recorded", None)
            assert facility.distance.measured_from is None


@pytest.mark.parametrize("case,rows,reason,facility_reason", [
    ("no_mapping", [], "no_mapping", None),
    ("no_amenity_row", [], "no_amenity_row", None),
    ("other_id_only", [amenity(1, AIRPORT)], "no_amenity_row", None),
    ("no_recorded_value", [amenity(1, distance=None)], None, "no_recorded_value"),
    ("negative", [amenity(1, distance="-0.1")], None, "negative_recorded_value"),
    ("unit_m", [amenity(1, unit="m")], None, "unexpected_unit"),
    ("unit_upper", [amenity(1, unit="KM")], None, "unexpected_unit"),
    ("unit_blank", [amenity(1, unit="  ")], None, "unexpected_unit"),
    ("unit_none", [amenity(1, unit=None)], None, "unexpected_unit"),
])
def test_amenity_unknown_reasons(case, rows, reason, facility_reason):
    config = _config_without("port") if case == "no_mapping" else CONFIG
    result = proximity.kind_proximity(rows, "port", config, zone_code=7)
    assert result.unknown_reason == reason and result.nearest_km is None
    if case == "no_mapping":
        assert result.amenity_id is None
    if facility_reason:
        (facility,) = result.facilities
        assert facility.distance.status == "unknown" and facility.distance.km is None
        assert facility.distance.method is None
        assert facility.distance.unknown_reason == facility_reason
    else:
        assert result.facilities == []


def test_absence_is_a_stated_zero_aggregate():
    for rows in ([], [amenity(1, AIRPORT, zone_code=7)]):
        result = proximity.kind_proximity(rows, "port", CONFIG, zone_code=7)
        assert result.unknown_reason == "no_amenity_row" and result.sources == []
        aggregate = result.absence_source.aggregate
        assert result.absence_source.rows == []
        assert (aggregate.table, aggregate.count) == ("zone_amenities", 0)
        assert aggregate.filter == f"zone_amenities with zone_code = 7 and amenity_id = {PORT}"
    other_zone = proximity.kind_proximity([], "airport", CONFIG, zone_code=12)
    assert other_zone.absence_source.aggregate.filter == f"zone_amenities with zone_code = 12 and amenity_id = {AIRPORT}"


def test_no_mapping_and_present_rows_carry_no_absence_citation():
    assert proximity.kind_proximity([], "port", _config_without("port"), zone_code=7).absence_source is None
    present = proximity.kind_proximity([amenity(1), amenity(2, distance=None)], "port", CONFIG, zone_code=7)
    assert present.absence_source is None and present.sources


def test_unit_with_surrounding_spaces_is_accepted_and_nothing_converted():
    result = proximity.kind_proximity([amenity(1, unit=" km ", distance="4")], "port", CONFIG, zone_code=7)
    assert result.nearest_km == Decimal("4") and result.facilities[0].distance.recorded_unit == " km "
    meters = proximity.kind_proximity([amenity(1, unit="m", distance="4000")], "port", CONFIG, zone_code=7)
    assert meters.nearest_km is None and meters.facilities[0].distance.km is None


def test_zero_recorded_is_kept():
    result = proximity.kind_proximity([amenity(1, distance="0")], "port", CONFIG, zone_code=7)
    assert result.nearest_km == Decimal("0") and result.facilities[0].distance.status == "known"


def test_label_variants_are_not_merged():
    rows = [amenity(1, label_fr="Port de Radès"), amenity(2, label_fr="Port de Rades ", distance="13"),
            amenity(3, label_fr="port de rades", distance="14"), amenity(4, label_fr="  ", distance="15")]
    facilities = proximity.kind_proximity(rows, "port", CONFIG, zone_code=7).facilities
    assert [f.facility_name_fr for f in facilities] == ["Port de Radès", "Port de Rades", "port de rades", None]
    assert [f.distance.sources[0].value for f in facilities] == ["1", "2", "3", "4"]
    same = proximity.kind_proximity([amenity(1, label_fr="Port A"), amenity(2, label_fr="Port A")], "port", CONFIG, zone_code=7)
    assert len(same.facilities) == 2


def test_several_rows_ordered_nearest_first():
    rows = [amenity(5, distance=None), amenity(4, distance="9"), amenity(3, distance="2"), amenity(2, distance="9"),
            amenity(1, unit="m")]
    result = proximity.kind_proximity(rows, "port", CONFIG, zone_code=7)
    assert [f.distance.sources[0].value for f in result.facilities] == ["3", "2", "4", "1", "5"]
    assert result.nearest_km == Decimal("2")
    assert [r.value for r in result.sources] == ["3", "2", "4", "1", "5"]


def test_lot_uses_its_zone_amenities_scope_zone():
    fake = FakeReads([zone()], [lot()], [amenity(1, PORT), amenity(2, AIRPORT, zone_code=8)])
    by_lot = _run(lambda: proximity.lot_proximity(LotProximityInput(lot_id=100)), fake)
    by_zone = _run(lambda: proximity.zone_proximity(ZoneProximityInput(zone_code=7)), fake)
    assert by_lot.scope == "zone" and by_lot.subject_kind == "lot" and by_lot.subject_id == 100
    assert by_lot.zone_code == 7 and by_zone.subject_kind == "zone"
    assert by_lot.kinds == by_zone.kinds
    assert fake.amenity_calls[0][0] == [7] and sorted(fake.amenity_calls[0][1]) == [AIRPORT, PORT, STATION]
    assert len(fake.amenity_calls) == 2  # one read per tool call, never services (the fake has no service reads)


def test_kind_none_returns_three_in_order():
    fake = FakeReads([zone()], [lot()], [])
    result = _run(lambda: proximity.zone_proximity(ZoneProximityInput(zone_code=7)), fake)
    assert [k.kind for k in result.kinds] == ["port", "airport", "station"]
    one = _run(lambda: proximity.zone_proximity(ZoneProximityInput(zone_code=7, kind="airport")), fake)
    assert [k.kind for k in one.kinds] == ["airport"] and one.kinds[0].unknown_reason == "no_amenity_row"
    assert result.data_version.run_id == "r1" and result.config == CONFIG_REF


def test_no_mapping_skips_the_read():
    fake = FakeReads([zone()])
    with service.use_reads(fake), service.use_config(_config_without("port"), CONFIG_REF):
        result = proximity.zone_proximity(ZoneProximityInput(zone_code=7, kind="port"))
    assert result.kinds[0].unknown_reason == "no_mapping" and fake.amenity_calls == []


# ---- services -------------------------------------------------------------------------------------------------

def test_service_recorded_and_straight_line():
    recorded, line = proximity.service_facts(svc("3.20", 1234.5), CONFIG)
    assert recorded.km == Decimal("3.20") and str(recorded.km) == "3.20" and recorded.method == "as_recorded"
    assert recorded.recorded_source == "osm" and recorded.recorded_manual is False
    assert line.km == Decimal("1.23") and line.method == "geodesic" and line.measured_from == "zone_location"
    assert [(r.table, r.column, r.value) for r in line.sources] == [("zone_services", "id", "55"),
                                                                    ("zones", "code", "7")]
    _, lot_line = proximity.service_facts(svc(kind="lot"), CONFIG)
    assert lot_line.measured_from == "lot_centroid"
    assert [(r.table, r.column) for r in lot_line.sources] == [
        ("zone_services", "id"), ("lots", "lot_id"), ("lot_footprints", "lot_id")]
    assert [r.value for r in lot_line.sources] == ["55", "100", "100"]


@pytest.mark.parametrize("metres,expected", [
    (111319.49, "111.32"), (1234.5, "1.23"), (1235.0, "1.24"), (1245.0, "1.24"), (0, "0.00"),
])
def test_geodesic_rounding(metres, expected):
    _, line = proximity.service_facts(svc(geodesic=metres), CONFIG)
    assert line.km == Decimal(expected) and str(line.km) == expected


@pytest.mark.parametrize("kwargs,reason", [
    ({"subject_status": "missing"}, "subject_location_missing"),
    ({"subject_status": "invalid"}, "subject_location_invalid"),
    ({"subject_status": "unparsable"}, "subject_location_unparsable"),
    ({"service_status": "missing"}, "service_location_missing"),
    ({"service_status": "invalid"}, "service_location_invalid"),
    ({"service_status": "unparsable"}, "service_location_unparsable"),
    ({"subject_status": "missing", "service_status": "invalid"}, "subject_location_missing"),
    ({"service_point": GeoPoint(lon=0.0, lat=0.0)}, "outside_plausibility_box"),
    ({"subject_point": GeoPoint(lon=0.0, lat=0.0)}, "outside_plausibility_box"),
    ({"geodesic": None}, "no_geodesic_value"),
])
def test_service_unknown_reasons(kwargs, reason):
    geodesic = kwargs.pop("geodesic") if "geodesic" in kwargs else 500.0
    _, line = proximity.service_facts(svc(geodesic=geodesic, **kwargs), CONFIG)
    assert line.status == "unknown" and line.km is None and line.method is None
    assert line.unknown_reason == reason


def test_outside_box_drops_the_value():
    box = CONFIG.services.plausibility_box
    for edge in (GeoPoint(lon=box.max_lon, lat=box.min_lat), GeoPoint(lon=box.min_lon, lat=box.max_lat)):
        _, on_edge = proximity.service_facts(svc(service_point=edge, geodesic=1000.0), CONFIG)
        assert on_edge.status == "known" and on_edge.km == Decimal("1.00")
    for outside in (GeoPoint(lon=box.max_lon + 0.0001, lat=box.min_lat), GeoPoint(lon=box.min_lon, lat=box.max_lat + 0.0001),
                    GeoPoint(lon=box.min_lon - 0.0001, lat=box.min_lat), GeoPoint(lon=box.min_lon, lat=box.min_lat - 0.0001)):
        _, line = proximity.service_facts(svc(service_point=outside, geodesic=1000.0), CONFIG)
        assert line.status == "unknown" and line.km is None and line.unknown_reason == "outside_plausibility_box"


def test_negative_recorded_is_unknown():
    recorded, line = proximity.service_facts(svc("-1"), CONFIG)
    assert recorded.status == "unknown" and recorded.km is None and recorded.unknown_reason == "negative_recorded_value"
    assert line.status == "known"
    missing, _ = proximity.service_facts(svc(None), CONFIG)
    assert missing.unknown_reason == "no_recorded_value" and missing.sources[0].table == "zone_services"
    zero, _ = proximity.service_facts(svc("0"), CONFIG)
    assert zero.km == Decimal("0") and zero.status == "known"


# ---- common ---------------------------------------------------------------------------------------------------

def _facts(result):
    for kind in result.kinds:
        yield from (f.distance for f in kind.facilities)


def test_each_fact_cites_its_rows():
    rows = [amenity(1, PORT), amenity(2, PORT, distance=None), amenity(3, AIRPORT, unit="m"), amenity(4, STATION)]
    fake = FakeReads([zone()], [lot()], rows)
    result = _run(lambda: proximity.zone_proximity(ZoneProximityInput(zone_code=7)), fake)
    facts = list(_facts(result))
    assert len(facts) == 4
    for fact in facts:
        assert len(fact.sources) == 1 and fact.sources[0].table == "zone_amenities"
    for kind in result.kinds:
        listed = [f.distance.sources[0] for f in kind.facilities]
        assert kind.sources == listed
    recorded, line = proximity.service_facts(svc(), CONFIG)
    assert recorded.sources and line.sources
    assert all(isinstance(f, DistanceFact) for f in (recorded, line))


def test_subject_refused():
    fake = FakeReads(
        [zone(7), zone(8, visible=False)],
        [lot(100, 7), lot(101, None), lot(102, 99), lot(103, 8)],
    )

    def refused(fn):
        with pytest.raises(SubjectNotFound) as caught:
            _run(fn, fake)
        return caught.value.reason

    assert refused(lambda: proximity.zone_proximity(ZoneProximityInput(zone_code=1))) == "not_found"
    assert refused(lambda: proximity.zone_proximity(ZoneProximityInput(zone_code=8))) == "zone_hidden"
    assert refused(lambda: proximity.lot_proximity(LotProximityInput(lot_id=1))) == "not_found"
    assert refused(lambda: proximity.lot_proximity(LotProximityInput(lot_id=101))) == "zone_withheld"
    assert refused(lambda: proximity.lot_proximity(LotProximityInput(lot_id=102))) == "zone_unknown"
    assert refused(lambda: proximity.lot_proximity(LotProximityInput(lot_id=103))) == "zone_hidden"
    assert fake.amenity_calls == []
    found_lot, found_zone = _run(lambda: proximity.subject_lot(100), fake)
    assert found_lot.lot_id == 100 and found_zone.code == 7
